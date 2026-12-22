"""The settings saved once, and what `report` says when it cannot start. No network, no model; every name here is invented."""
import argparse
import json
import os

from groundswell import __main__ as cli
from groundswell import settings, watch


def test_saved_settings_come_back_and_an_option_given_comes_first(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert settings.load() == {}
    p = settings.save({"model": "http://127.0.0.1:8080", "model_name": 'a "quoted" name', "exa_key_file": "/k/file", "searx": "", "other": "x"})
    assert p == str(tmp_path / "groundswell" / "config.toml") and (os.name != "posix" or oct(os.stat(p).st_mode & 0o777) == "0o600")
    assert settings.load() == {"model": "http://127.0.0.1:8080", "model_name": 'a "quoted" name', "exa_key_file": "/k/file"}
    a = argparse.Namespace(model="http://other:1", model_name="", searx="", exa_key_file="", engines="")
    assert settings.fill(a) == [] and a.model == "http://other:1" and a.model_name == 'a "quoted" name' and a.exa_key_file == "/k/file"
    assert "the key" not in open(p).read().lower() or "exa_key_file" in open(p).read()


def test_with_nothing_saved_the_command_says_how_to_give_them(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert cli.main(["report", "A question", "--out", str(tmp_path / "run")]) == 1
    err = capsys.readouterr().err
    assert "no --model and no --model-name" in err and "groundswell check --model URL" in err
    assert not (tmp_path / "run").exists()


def test_report_does_not_start_without_a_search(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    assert cli.main(["report", "A question", "--out", str(tmp_path / "run"), "--model", "http://127.0.0.1:9", "--model-name", "m"]) == 1
    assert "not starting: no search. Give an Exa key" in capsys.readouterr().err and not (tmp_path / "run").exists()


def test_a_key_file_others_can_read_is_seen(tmp_path):
    f = tmp_path / "key"
    f.write_text("k")
    if os.name != "posix":                  # who may read a file is not in its mode there
        assert not settings.read_by_others(str(f))
        return
    os.chmod(f, 0o644)
    assert settings.read_by_others(str(f))
    os.chmod(f, 0o600)
    assert not settings.read_by_others(str(f)) and not settings.read_by_others(str(tmp_path / "absent"))


def test_report_goes_on_only_in_a_folder_whose_gathering_finished_with_the_same_question_and_model(tmp_path):
    a = argparse.Namespace(out=str(tmp_path), query="A question", model_name="m")
    assert "holds no finished gathering" in cli._cannot_resume(a)
    (tmp_path / "record.json").write_text(json.dumps({"status": "stopped", "question": "A question", "model": "m"}))
    (tmp_path / "gather.json").write_text("{}")
    assert "is not resumed" in cli._cannot_resume(a) and "paid, again" in cli._cannot_resume(a)
    (tmp_path / "record.json").write_text(json.dumps({"status": "done", "question": "A question", "model": "m"}))
    assert cli._cannot_resume(a) == ""
    assert "another question" in cli._cannot_resume(argparse.Namespace(out=str(tmp_path), query="Another", model_name="m"))
    assert "only with that model" in cli._cannot_resume(argparse.Namespace(out=str(tmp_path), query="A question", model_name="other"))


def test_the_line_for_a_person_waiting(tmp_path):
    assert watch.line(str(tmp_path)) == "starting"
    ev = [{"event": "item_start", "item": 0, "question": "Who  owns\nit?", "t": 1.0}, {"event": "page", "ok": True, "t": 2.0}, {"event": "page", "ok": False, "t": 3.0},
          {"event": "extracted", "claims": 4, "t": 130.0}]
    (tmp_path / "progress.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
    assert watch.line(str(tmp_path)) == "   2 min  gathering: 1 pages read, 4 claims, on question 1: Who owns it?"


def test_without_a_searxng_instance_only_the_paid_search_is_asked():
    import httpx
    from groundswell import search
    from groundswell.context import Config

    def no_call(request):
        raise AssertionError("SearXNG was asked: " + str(request.url))

    def paid(request):
        return httpx.Response(200, json={"results": [{"url": "https://example.org/a", "title": "A", "text": "words"}], "costDollars": {"total": 0.005}})
    cfg = Config(search_reserve="first")
    s = search.build(cfg, "", "", reserve_key="k", transport=httpx.MockTransport(no_call), reserve_transport=httpx.MockTransport(paid))
    hits = s.search("a question", 5)
    assert [h.url for h in hits] == ["https://example.org/a"] and s.last_search == {"providers": [search.RESERVE_NAME], "error": ""}
    empty = search.build(cfg, "", "", reserve_key="k", transport=httpx.MockTransport(no_call),
                         reserve_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"results": []})))
    assert empty.search("a question", 5) == [] and empty.last_search["error"] == ""


def test_a_key_file_that_is_not_there_is_one_line_and_no_folder_is_made(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    from groundswell import preflight
    monkeypatch.setattr(preflight, "run_checks", lambda *a, **k: {"ok": True, "checks": []})        # the model server is well
    code = cli.main(["report", "A question", "--out", str(tmp_path / "run"), "--model", "http://127.0.0.1:9", "--model-name", "m",
                     "--exa-key-file", str(tmp_path / "no-such-file")])
    err = capsys.readouterr().err
    assert code == 1 and "cannot be read" in err and "--exa-key-file FILE" in err and "Traceback" not in err


def test_a_model_server_that_does_not_answer_leaves_no_folder_behind(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    out = tmp_path / "run"
    code = cli.main(["report", "A question", "--out", str(out), "--model", "http://127.0.0.1:9", "--model-name", "m", "--searx", "http://127.0.0.1:9"])
    err = capsys.readouterr().err
    assert code == 1 and "not starting:" in err and "does not answer at http://127.0.0.1:9" in err and not out.exists()


def test_a_refused_run_left_in_a_folder_is_named_as_such(tmp_path):
    (tmp_path / "record.json").write_text(json.dumps({"status": "refused", "question": "A question", "model": "m"}))
    why = cli._cannot_resume(argparse.Namespace(out=str(tmp_path), query="A question", model_name="m"))
    assert "refused before it searched anything" in why and "paid" not in why


def test_report_does_not_start_when_the_months_limit_of_the_paid_search_is_reached(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("EXA_API_KEY", "k")
    from groundswell import paid_store
    monkeypatch.setattr(paid_store.PaidStore, "month_spent", lambda self: 4.90)
    out = tmp_path / "run"
    assert cli.main(["report", "A question", "--out", str(out), "--model", "http://127.0.0.1:9", "--model-name", "m"]) == 1
    err = capsys.readouterr().err
    assert "cost 4.90 USD this month and the limit is 5.00" in err and "--search-month-usd N" in err and not out.exists()


def test_the_version_is_said(capsys):
    import pytest
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert capsys.readouterr().out.startswith("groundswell ")
