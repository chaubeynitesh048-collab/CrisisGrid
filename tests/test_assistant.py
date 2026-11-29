from unittest import mock

from crisisgrid import assistant, engine

ZONES = engine.build_city()
SCEN = ("flood", 7, 4, 2)
RES = {"ambulances": 10, "food_kits": 500, "boats": 4}


def ask(q):
    return assistant.local_answer(q, ZONES, SCEN, RES)


def test_intents_answer_from_engine_data():
    assert "people are affected" in ask("How many people affected?")
    assert "Zone" in ask("Which zone needs help first?")
    assert "ambulances" in ask("Where should I send ambulances?")
    assert "hospitals" in ask("what about hospital and power?")
    assert "Restore" in ask("recovery order?")
    assert "Trust" in ask("how do you verify a report?")


def test_unknown_question_returns_help():
    assert ask("tell me a joke") == assistant.HELP


def test_without_key_answer_is_local():
    with mock.patch.dict("os.environ", {}, clear=True):
        out = assistant.reply("people affected?", ZONES, SCEN, RES)
    assert out["source"] == "local"


def test_llm_failure_falls_back_to_local():
    with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "x"}), \
         mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
        out = assistant.reply("people affected?", ZONES, SCEN, RES)
    assert out["source"] == "local" and "people are affected" in out["answer"]
