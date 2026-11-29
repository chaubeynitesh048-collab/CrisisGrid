import re
import pytest
from app import create_app

PW = "Strong123"


@pytest.fixture
def client(tmp_path):
    app = create_app({"TESTING": True, "DEMO_TOKEN": "demo-test", "DATABASE": str(tmp_path / "t.db"), "DEV_SHOW_RESET_LINK": True})
    return app.test_client()


def token(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="(\w+)"', html).group(1)


def post(client, path, data, page="/login"):
    return client.post(path, data={**data, "csrf_token": token(client, page)})


def register(client, email="a@b.co", pw=PW):
    return post(client, "/register", {"name": "Asha", "email": email, "password": pw, "confirm": pw}, "/register")


def login(client, email="a@b.co", pw=PW):
    return post(client, "/login", {"email": email, "password": pw})


def test_pages_load_and_security_headers(client):
    for path in ("/", "/login", "/register", "/forgot"):
        r = client.get(path)
        assert r.status_code == 200
    assert "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY"


def test_post_without_csrf_is_rejected(client):
    assert client.post("/login", data={"email": "a@b.co", "password": PW}).status_code == 400


def test_register_validation(client):
    assert register(client, pw="short").status_code == 400
    assert register(client, email="nope").status_code == 400
    assert register(client).status_code == 302
    assert register(client).status_code == 400  # duplicate


def test_login_flow_and_dashboard_protection(client):
    assert client.get("/dashboard").status_code == 302
    register(client)
    assert login(client, pw="Wrong1234").status_code == 401
    assert login(client).status_code == 302
    assert client.get("/dashboard").status_code == 200
    post(client, "/logout", {}, "/dashboard")
    assert client.get("/dashboard").status_code == 302


def test_login_is_throttled_after_repeated_failures(client):
    register(client)
    codes = [login(client, pw="Wrong1234").status_code for _ in range(6)]
    assert codes[-1] == 429


def test_forgot_and_reset_password(client):
    register(client)
    html = post(client, "/forgot", {"email": "a@b.co"}, "/forgot").get_data(as_text=True)
    html = client.get("/forgot").get_data(as_text=True)
    link = re.search(r"/reset/[\w-]+", html)
    assert link  # dev mode shows the link
    r = client.post(link.group(0), data={"password": "Newpass99", "confirm": "Newpass99",
                                         "csrf_token": token(client, link.group(0))})
    assert r.status_code == 302
    assert login(client, pw="Newpass99").status_code == 302
    assert client.get(link.group(0)).status_code == 302  # token is single use


def test_unknown_email_gets_same_forgot_message(client):
    r = post(client, "/forgot", {"email": "ghost@x.co"}, "/forgot")
    assert r.status_code == 302


def test_api_requires_login_then_works(client):
    assert client.get("/api/city").status_code == 401
    register(client)
    login(client)
    t = token(client, "/dashboard")
    body = {"kind": "flood", "severity": 7, "r": 4, "c": 2,
            "resources": {"ambulances": 10, "food_kits": 500, "boats": 4}}
    r = client.post("/api/analyze", json=body, headers={"X-CSRF-Token": t})
    assert r.status_code == 200 and r.get_json()["people"] > 0
    bad = client.post("/api/analyze", json={**body, "severity": 99}, headers={"X-CSRF-Token": t})
    assert bad.status_code == 400
    assert client.post("/api/analyze", json=body).status_code == 400  # no CSRF header
    tr = client.post("/api/trust", json={"reports": [{"zone": "B3", "source": "sensor"}]}, headers={"X-CSRF-Token": t})
    assert tr.get_json()["results"][0]["label"] == "likely"
    assert client.post("/api/trust", json={"reports": [{"zone": "ZZ", "source": "x"}]}, headers={"X-CSRF-Token": t}).status_code == 400
    assert client.get("/api/rehearsal/river-surge").status_code == 200
    sc = client.post("/api/rehearsal/river-surge", json={"plan": {}}, headers={"X-CSRF-Token": t})
    assert sc.get_json()["grade"] == "Not ready"


def test_demo_token_opens_dashboard_without_account(client):
    assert client.get("/demo/wrong").status_code == 403
    assert client.get("/dashboard").status_code == 302
    assert client.get("/demo/demo-test").status_code == 302
    assert client.get("/dashboard").status_code == 200
    assert client.get("/api/city").status_code == 200


def test_demo_form_checks_token_and_csrf(client):
    assert client.post("/demo", data={"token": "demo-test"}).status_code == 400
    assert post(client, "/demo", {"token": "nope"}).status_code == 403
    assert post(client, "/demo", {"token": "demo-test"}).status_code == 302


def test_chat_api_validates_and_answers(client):
    register(client)
    login(client)
    t = token(client, "/dashboard")
    scen = {"kind": "flood", "severity": 7, "r": 4, "c": 2,
            "resources": {"ambulances": 10, "food_kits": 500, "boats": 4}}
    ok = client.post("/api/chat", json={"question": "people affected?", "scenario": scen},
                     headers={"X-CSRF-Token": t})
    assert ok.status_code == 200 and ok.get_json()["source"] == "local"
    for body in ({"question": "", "scenario": scen}, {"question": "x" * 501, "scenario": scen},
                 {"question": "hi", "scenario": {}}):
        assert client.post("/api/chat", json=body, headers={"X-CSRF-Token": t}).status_code == 400


def test_proxy_headers_give_each_client_its_own_throttle(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "p.db"), "TRUST_PROXY": True})
    c = app.test_client()
    t = token(c)
    def attempt(ip):
        return c.post("/login", data={"email": "x@y.co", "password": "bad", "csrf_token": t},
                      headers={"X-Forwarded-For": ip}).status_code
    codes = [attempt("1.1.1.1") for _ in range(6)]
    assert codes[-1] == 429
    assert attempt("2.2.2.2") == 401  # another visitor is not locked out


def test_history_saved_for_users_but_not_for_demo(client):
    register(client)
    login(client)
    t = token(client, "/dashboard")
    body = {"kind": "fire", "severity": 8, "r": 1, "c": 1, "resources": {"ambulances": 1, "food_kits": 1, "boats": 1}}
    client.post("/api/analyze", json=body, headers={"X-CSRF-Token": t})
    items = client.get("/api/history").get_json()["items"]
    assert len(items) == 1 and items[0]["kind"] == "fire" and items[0]["zone"] == "B2"
    client.get("/demo/demo-test")
    t = token(client, "/dashboard")
    client.post("/api/analyze", json=body, headers={"X-CSRF-Token": t})
    assert client.get("/api/history").get_json() == {"items": [], "demo": True}
