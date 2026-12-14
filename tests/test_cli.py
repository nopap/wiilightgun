import sys

from wiilightgun import cli


def run(args, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))   # no calibration -> no pointer
    return cli.main(args)


def test_game_starts_even_without_pointer_and_returns_its_exit_code(monkeypatch, tmp_path):
    assert run(["run", "--simulate", "--wait", "0.3", "--", sys.executable, "-c", "raise SystemExit(7)"], monkeypatch, tmp_path) == 7


def test_game_arguments_starting_with_dash_are_passed_through(monkeypatch, tmp_path):
    out = tmp_path / "args.txt"
    code = f"import sys;open({str(out)!r},'w').write(' '.join(sys.argv[1:]))"
    run(["run", "--simulate", "--wait", "0.2", "--", sys.executable, "-c", code, "-gl", "--fullscreen", "x"], monkeypatch, tmp_path)
    assert out.read_text() == "-gl --fullscreen x"


def test_missing_calibration_is_logged_not_fatal(monkeypatch, tmp_path):
    run(["run", "--simulate", "--wait", "0.3", "--", sys.executable, "-c", "pass"], monkeypatch, tmp_path)
    log = (tmp_path / "cache" / "wiilightgun" / "run.log").read_text()
    assert "calibration" in log.lower()


def test_unknown_command_does_not_crash(monkeypatch, tmp_path):
    assert run(["run", "--simulate", "--wait", "0.1", "--", "/nonexistent/game"], monkeypatch, tmp_path) == 127


def test_steam_environment_is_restored_for_the_game(monkeypatch):
    monkeypatch.setenv("WLG_LD_PRELOAD", "/steam/overlay.so")
    monkeypatch.setenv("WLG_LD_LIBRARY_PATH", "")
    monkeypatch.delenv("LD_PRELOAD", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/clean")
    env = cli._child_env()
    assert env["LD_PRELOAD"] == "/steam/overlay.so"
    assert "LD_LIBRARY_PATH" not in env and not any(k.startswith("WLG_") for k in env)


def test_hotd_flag_is_accepted_and_logged(monkeypatch, tmp_path):
    assert run(["run", "--simulate", "--hotd", "--wait", "0.2", "--", sys.executable, "-c", "pass"], monkeypatch, tmp_path) == 0
    assert "HOTD" in (tmp_path / "cache" / "wiilightgun" / "run.log").read_text()


def test_relative_flag_is_accepted_and_logged(monkeypatch, tmp_path):
    code = run(["run", "--simulate", "--relative", "--counts", "2400", "--wait", "0.2", "--", sys.executable, "-c", "pass"],
               monkeypatch, tmp_path)
    assert code == 0
    assert "2400" in (tmp_path / "cache" / "wiilightgun" / "run.log").read_text()


def test_blueestate_flag_is_accepted_and_logged(monkeypatch, tmp_path):
    assert run(["run", "--simulate", "--blueestate", "--wait", "0.2", "--", sys.executable, "-c", "pass"], monkeypatch, tmp_path) == 0
    log = (tmp_path / "cache" / "wiilightgun" / "run.log").read_text()
    assert "Blue Estate" in log and "relatif" in log.lower()
