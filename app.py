"""CrisisGrid web app: auth, dashboard and JSON API around crisisgrid.engine."""
import hashlib
import os
import re
import secrets
import sqlite3
import time
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from crisisgrid import assistant, engine

ZONES = engine.build_city()
ZONE_IDS = {z["id"] for z in ZONES}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DUMMY_HASH = generate_password_hash("timing-equaliser")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE, pw_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scenarios (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL,
  severity INTEGER NOT NULL, zone TEXT NOT NULL, people INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS resets (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires REAL NOT NULL);
"""


def valid_password(pw):
    return len(pw) >= 8 and re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)


def int_field(data, key, lo, hi):
    v = data.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError(f"{key} must be a whole number from {lo} to {hi}")
    return v


def parse_scenario(d):
    rs = d.get("resources")
    if not isinstance(rs, dict):
        raise ValueError("resources must be an object")
    res = {k: int_field(rs, k, 0, 100000) for k in engine.RESOURCES}
    return (d.get("kind"), int_field(d, "severity", 1, 10),
            int_field(d, "r", 0, engine.SIZE - 1), int_field(d, "c", 0, engine.SIZE - 1), res)


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("CRISISGRID_DB", "instance/crisisgrid.db"),
        DEMO_TOKEN=os.environ.get("DEMO_TOKEN", "crisisgrid-demo-2026"),
        DEV_SHOW_RESET_LINK=os.environ.get("CRISISGRID_DEV") == "1",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
        TRUST_PROXY=os.environ.get("TRUST_PROXY") == "1",
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024)
    if config:
        app.config.update(config)
    if app.config["TRUST_PROXY"]:  # behind Render's proxy: use the real client IP and HTTPS scheme
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    os.makedirs(os.path.dirname(app.config["DATABASE"]) or ".", exist_ok=True)
    with sqlite3.connect(app.config["DATABASE"]) as con:
        con.executescript(SCHEMA)
    app.extensions["fails"] = {}

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        con = g.pop("db", None)
        if con:
            con.close()

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def protect():
        if request.method == "POST":
            sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            expected = session.get("csrf")
            if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
                abort(400)

    @app.after_request
    def headers(resp):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; form-action 'self'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def login_required(view):
        @wraps(view)
        def wrapped(*a, **kw):
            if "user_id" not in session:
                if request.path.startswith("/api/"):
                    return jsonify(error="Log in to continue"), 401
                return redirect(url_for("login"))
            return view(*a, **kw)
        return wrapped

    def throttled(key, limit=5, window=300):
        now = time.time()
        hits = [t for t in app.extensions["fails"].get(key, []) if now - t < window]
        app.extensions["fails"][key] = hits
        return len(hits) >= limit

    # ---- pages & auth ----
    @app.get("/")
    def home():
        return render_template("home.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "GET":
            return render_template("auth.html", mode="register")
        name = request.form.get("name", "").strip()[:80]
        email = request.form.get("email", "").strip().lower()[:120]
        pw, pw2 = request.form.get("password", ""), request.form.get("confirm", "")
        error = None
        if not name:
            error = "Enter your name."
        elif not EMAIL_RE.match(email):
            error = "Enter a valid email address, like name@example.com."
        elif not valid_password(pw):
            error = "Use at least 8 characters with a letter and a number."
        elif pw != pw2:
            error = "The two passwords do not match."
        elif db().execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            error = "That email is already registered. Log in instead."
        if error:
            return render_template("auth.html", mode="register", error=error, name=name, email=email), 400
        db().execute("INSERT INTO users (name, email, pw_hash) VALUES (?,?,?)",
                     (name, email, generate_password_hash(pw)))
        db().commit()
        flash("Account created. Log in to open your dashboard.", "ok")
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_template("auth.html", mode="login")
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        key = f"{request.remote_addr}:{email}"
        if throttled(key):
            return render_template("auth.html", mode="login", email=email,
                                   error="Too many attempts. Wait 5 minutes and try again."), 429
        user = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not check_password_hash(user["pw_hash"] if user else DUMMY_HASH, pw) or not user:
            app.extensions["fails"].setdefault(key, []).append(time.time())
            return render_template("auth.html", mode="login", email=email,
                                   error="Email or password is incorrect."), 401
        session.clear()  # new session on login prevents fixation
        session["user_id"], session["name"] = user["id"], user["name"]
        return redirect(url_for("dashboard"))

    def start_demo(token):
        """Passwordless demo session (no DB user). Disable by setting DEMO_TOKEN to an empty value."""
        key = f"{request.remote_addr}:demo"
        expected = app.config["DEMO_TOKEN"]
        if expected and token and not throttled(key) and secrets.compare_digest(token.encode(), expected.encode()):
            session.clear()
            session["user_id"], session["name"] = "demo", "Demo visitor"
            return redirect(url_for("dashboard"))
        app.extensions["fails"].setdefault(key, []).append(time.time())
        return render_template("auth.html", mode="login", error="Demo token is not valid."), 403

    @app.get("/demo/<token>")
    def demo_link(token):
        return start_demo(token)

    @app.post("/demo")
    def demo_form():
        return start_demo(request.form.get("token", "").strip())

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("home"))

    @app.route("/forgot", methods=["GET", "POST"])
    def forgot():
        if request.method == "GET":
            return render_template("auth.html", mode="forgot")
        email = request.form.get("email", "").strip().lower()
        user = db().execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if user:
            token = secrets.token_urlsafe(32)
            db().execute("INSERT INTO resets VALUES (?,?,?)",
                         (hashlib.sha256(token.encode()).hexdigest(), user["id"], time.time() + 1800))
            db().commit()
            link = url_for("reset", token=token)
            app.logger.warning("Password reset link (wire to email in production): %s", link)
            if app.config["DEV_SHOW_RESET_LINK"]:
                flash(f"Dev mode reset link: {link}", "ok")
        # same message either way, so attackers cannot discover registered emails
        flash("If that email is registered, a reset link is on its way. It works for 30 minutes.", "ok")
        return redirect(url_for("forgot"))

    @app.route("/reset/<token>", methods=["GET", "POST"])
    def reset(token):
        th = hashlib.sha256(token.encode()).hexdigest()
        row = db().execute("SELECT * FROM resets WHERE token_hash=? AND expires>?", (th, time.time())).fetchone()
        if not row:
            flash("This reset link is invalid or has expired. Request a new one.", "error")
            return redirect(url_for("forgot"))
        if request.method == "GET":
            return render_template("auth.html", mode="reset")
        pw, pw2 = request.form.get("password", ""), request.form.get("confirm", "")
        if not valid_password(pw) or pw != pw2:
            return render_template("auth.html", mode="reset",
                                   error="Use matching passwords with 8+ characters, a letter and a number."), 400
        db().execute("UPDATE users SET pw_hash=? WHERE id=?", (generate_password_hash(pw), row["user_id"]))
        db().execute("DELETE FROM resets WHERE user_id=?", (row["user_id"],))
        db().commit()
        flash("Password changed. Log in with your new password.", "ok")
        return redirect(url_for("login"))

    @app.get("/dashboard")
    @login_required
    def dashboard():
        return render_template("dashboard.html", size=engine.SIZE)

    # ---- JSON API ----
    @app.get("/api/city")
    @login_required
    def api_city():
        return jsonify(zones=ZONES, resources=list(engine.RESOURCES))

    @app.post("/api/analyze")
    @login_required
    def api_analyze():
        d = request.get_json(silent=True) or {}
        try:
            kind, sev, r, c, res = parse_scenario(d)
            impacts = engine.simulate(ZONES, kind, sev, r, c)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        casc = engine.cascade(ZONES, impacts)
        people = sum(i["affected"] for i in impacts)
        if isinstance(session["user_id"], int):  # demo visitors are not saved
            db().execute("INSERT INTO scenarios (user_id, kind, severity, zone, people, created) VALUES (?,?,?,?,?,?)",
                         (session["user_id"], kind, sev, f"{engine.ROWS[r]}{c + 1}", people, time.time()))
            db().commit()
        return jsonify(
            impacts=impacts,
            people=people,
            cascade=casc,
            plan=engine.optimize(impacts, res),
            explain=engine.explain(ZONES, impacts),
            recovery=engine.recovery(casc["final"]))

    @app.get("/api/history")
    @login_required
    def api_history():
        if not isinstance(session["user_id"], int):
            return jsonify(items=[], demo=True)
        rows = db().execute("SELECT kind, severity, zone, people, created FROM scenarios "
                            "WHERE user_id=? ORDER BY id DESC LIMIT 20", (session["user_id"],)).fetchall()
        return jsonify(demo=False, items=[
            {"kind": r["kind"], "severity": r["severity"], "zone": r["zone"], "people": r["people"],
             "when": time.strftime("%d %b %H:%M UTC", time.gmtime(r["created"]))} for r in rows])

    @app.post("/api/chat")
    @login_required
    def api_chat():
        d = request.get_json(silent=True) or {}
        q = d.get("question")
        if not isinstance(q, str) or not q.strip() or len(q) > 500:
            return jsonify(error="Ask a question of up to 500 characters."), 400
        try:
            kind, sev, r, c, res = parse_scenario(d.get("scenario") or {})
            return jsonify(assistant.reply(q.strip(), ZONES, (kind, sev, r, c), res))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/trust")
    @login_required
    def api_trust():
        reports = (request.get_json(silent=True) or {}).get("reports")
        ok = isinstance(reports, list) and 0 < len(reports) <= 200 and all(
            isinstance(r, dict) and r.get("zone") in ZONE_IDS and r.get("source") in engine.SOURCE_WEIGHT
            for r in reports)
        if not ok:
            return jsonify(error="Send 1-200 reports like {zone: 'B3', source: 'citizen|sensor|official'}"), 400
        return jsonify(results=engine.trust(reports))

    @app.get("/api/rehearsal/<key>")
    @login_required
    def api_rehearsal(key):
        if key not in engine.SCENARIOS:
            abort(404)
        return jsonify(engine.rehearsal_brief(key, ZONES))

    @app.post("/api/rehearsal/<key>")
    @login_required
    def api_rehearsal_score(key):
        if key not in engine.SCENARIOS:
            abort(404)
        plan = (request.get_json(silent=True) or {}).get("plan")
        if not isinstance(plan, dict) or not all(
                k in ZONE_IDS and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100
                for k, v in plan.items()):
            return jsonify(error="plan must map zone ids to whole numbers from 0 to 100"), 400
        return jsonify(engine.rehearsal_score(key, ZONES, plan))

    return app


if __name__ == "__main__":
    create_app().run(debug=os.environ.get("CRISISGRID_DEV") == "1")
