"""The dev load command: it refuses the app's normal data folder and builds into the folder it is given."""
import logging
import os
from datetime import date

import pytest

import config
import modules.database as database
from modules.sample_company import builder, load
from modules.services import auth, keys
from tests.ledger_helpers import TEST_CHAIN_KEY

PASSWORD = "typed at the prompt for the test"


@pytest.fixture
def restore_config(monkeypatch):
    """load.run points config at the folder it is given; put every value back afterwards."""
    for name in ("DATA_DIR", "BASE_PROJECT_DIR", "MASTER_DB_PATH", "COMPANIES_DIR", "UPLOAD_DIR", "BACKUP_DIR", "LOG_DIR",
                 "LOG_FILE"):
        monkeypatch.setattr(config, name, getattr(config, name))
    monkeypatch.setattr(database, "BACKUP_DIR", database.BACKUP_DIR, raising=False)
    monkeypatch.setattr(keys, "_provider", keys.FixedKeyProvider(TEST_CHAIN_KEY))


def test_the_normal_data_folders_are_refused(tmp_path):
    normal = tmp_path / "normal"
    env = {"LOCALAPPDATA": str(tmp_path / "local"), "PROGRAMDATA": str(tmp_path / "program"),
           config.DATA_DIR_ENV: str(tmp_path / "chosen")}
    for folder in (tmp_path / "local" / "StrataLedger-dev", tmp_path / "program" / "StrataLedger", tmp_path / "chosen",
                   normal, normal / "Companies", tmp_path):
        with pytest.raises(load.RefusedFolder):
            load.check_data_dir(folder, environ=env, current=str(normal))
    assert not normal.exists() and not (tmp_path / "chosen").exists()          # a refusal writes nothing


def test_another_folder_is_accepted(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path / "local")}
    assert load.check_data_dir(tmp_path / "sample", environ=env, current=str(tmp_path / "normal")) == str(tmp_path / "sample")


def test_the_default_folders_match_the_ones_config_picks(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path / "local")}
    assert os.path.normcase(load.default_data_dirs(env)[0]) == os.path.normcase(
        config.resolve_data_dir(env, False, config.RESOURCE_DIR))


def test_run_pointed_at_the_normal_folder_is_refused_before_anything_is_written(tmp_path, restore_config):
    normal = tmp_path / "StrataLedger-dev"
    asked = []
    with pytest.raises(load.RefusedFolder):
        load.run(normal, date(2026, 11, 12), ask_new_master=lambda: asked.append("new") or ("m", PASSWORD),
                 ask_login=lambda: asked.append("login") or ("m", PASSWORD), environ={"LOCALAPPDATA": str(tmp_path)},
                 current=str(normal))
    assert asked == [] and not normal.exists()


def test_main_refuses_the_normal_folder_and_touches_nothing(tmp_path, monkeypatch, capsys, restore_config):
    """The command, pointed at the normal data folder (a stand-in here, never the real one), exits 2 and writes nothing."""
    normal = tmp_path / "StrataLedger-dev"
    normal.mkdir()
    for prompt in ("_prompt_new_master", "_prompt_login"):
        monkeypatch.setattr(load, prompt, lambda: pytest.fail("the command asked for a password in a refused folder"))
    code = load.main(["--data-dir", str(normal), "--as-of", "2026-11-12"],
                     environ={"LOCALAPPDATA": str(tmp_path)}, current=str(normal))
    assert code == 2 and "Refused" in capsys.readouterr().err
    assert os.listdir(normal) == []


def test_run_makes_the_master_asks_nothing_else_and_builds(tmp_path, restore_config):
    folder = tmp_path / "sample-data"
    progress = []
    result = load.run(folder, date(2026, 11, 12), ask_new_master=lambda: ("samplemaster", PASSWORD),
                      ask_login=lambda: ("samplemaster", PASSWORD), progress=lambda *a: progress.append(a),
                      environ={"LOCALAPPDATA": str(tmp_path / "local")}, current=str(tmp_path / "normal"),
                      key_provider=keys.FixedKeyProvider(TEST_CHAIN_KEY))
    assert set(result.counts) == {"WSB", "WSBAZ", "WEQ"} and progress[-1][0] == progress[-1][1]
    master = str(folder / "system_master.db")
    assert auth.master_setup_state(master) == "ready"
    assert sorted(n for n in os.listdir(folder / "Companies") if n.endswith(".db")) == ["WEQ.db", "WSB.db", "WSBAZ.db"]
    # The password is stored only as the normal setup stores it (a hash), never as text, in any file under the folder.
    for root, _dirs, files in os.walk(folder):
        for name in files:
            with open(os.path.join(root, name), "rb") as handle:
                assert PASSWORD.encode() not in handle.read(), name


def test_a_drive_root_is_refused_with_or_without_a_trailing_separator(tmp_path):
    drive = os.path.splitdrive(os.path.abspath(tmp_path))[0] or ""
    roots = [drive + os.sep, os.sep] + ([drive, drive + "/"] if drive else [])
    for root in roots:
        with pytest.raises(load.RefusedFolder):
            load.check_data_dir(root, environ={"LOCALAPPDATA": str(tmp_path / "local")}, current=str(tmp_path / "normal"))


def test_a_trailing_separator_changes_nothing(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path / "local")}
    normal = tmp_path / "normal"
    for folder in (tmp_path / "local" / "StrataLedger-dev", normal, normal / "Companies"):
        for text in (str(folder), str(folder) + os.sep, str(folder) + "/"):
            with pytest.raises(load.RefusedFolder):
                load.check_data_dir(text, environ=env, current=str(normal))
    for text in (str(tmp_path / "sample"), str(tmp_path / "sample") + os.sep):
        assert os.path.normcase(load.check_data_dir(text, environ=env, current=str(normal))) == os.path.normcase(str(tmp_path / "sample"))
    # the "normal" folder itself named with a trailing separator in the environment
    with pytest.raises(load.RefusedFolder):
        load.check_data_dir(tmp_path / "chosen", environ={config.DATA_DIR_ENV: str(tmp_path / "chosen") + os.sep},
                            current=str(normal))


def test_no_sample_password_is_in_any_file_or_output_of_a_real_build(tmp_path, restore_config, monkeypatch, capsys, caplog):
    """Every password the builder hands out (one per sample user, plus the Master's) is looked for in every file under
    the folder (databases, logs) and in everything printed or logged during the build (verifier's V5)."""
    handed_out = []
    real = builder._unknown_password
    monkeypatch.setattr(builder, "_unknown_password", lambda: handed_out.append(real()) or handed_out[-1])
    folder = tmp_path / "sample-data"
    with caplog.at_level(logging.DEBUG):
        load.run(folder, date(2026, 11, 12), ask_new_master=lambda: ("samplemaster", PASSWORD),
                 ask_login=lambda: ("samplemaster", PASSWORD), progress=load._progress,
                 environ={"LOCALAPPDATA": str(tmp_path / "local")}, current=str(tmp_path / "normal"),
                 key_provider=keys.FixedKeyProvider(TEST_CHAIN_KEY))
    assert len(handed_out) == 17 and len(set(handed_out)) == 17
    secrets_ = [p.encode() for p in handed_out + [PASSWORD]]
    seen_files = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            seen_files += 1
            with open(os.path.join(root, name), "rb") as handle:
                data = handle.read()
            for secret in secrets_:
                assert secret not in data, name
    assert seen_files >= 4
    captured = capsys.readouterr()
    output = (captured.out + captured.err + caplog.text).encode()
    for secret in secrets_:
        assert secret not in output
    log_file = config.LOG_FILE
    if os.path.exists(log_file):
        with open(log_file, "rb") as handle:
            data = handle.read()
        assert all(secret not in data for secret in secrets_)


def test_the_root_of_any_drive_is_refused_even_a_drive_that_holds_no_normal_folder(tmp_path):
    """The explicit root rule, apart from the "holds a normal folder" rule: Z:\ is refused though no normal folder is on Z."""
    if os.name != "nt":
        pytest.skip("drive letters are a Windows matter")
    env = {"LOCALAPPDATA": str(tmp_path / "local")}
    for root in ("Z:" + os.sep, "Z:", "Z:/"):
        with pytest.raises(load.RefusedFolder):
            load.check_data_dir(root, environ=env, current=str(tmp_path / "normal"))
    assert load.check_data_dir("Z:" + os.sep + "sample", environ=env, current=str(tmp_path / "normal")).lower().endswith("sample")
