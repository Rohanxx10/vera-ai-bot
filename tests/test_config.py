import os

from vera.config import load_dotenv


def test_dotenv_loads_and_does_not_override(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("# c\nA_KEY=one\nB_KEY=\"two words\"\nC_KEY=\nD_KEY=keep_me\n", encoding="utf-8")
    monkeypatch.delenv("A_KEY", raising=False)
    monkeypatch.delenv("B_KEY", raising=False)
    monkeypatch.delenv("C_KEY", raising=False)
    monkeypatch.setenv("D_KEY", "already")
    assert load_dotenv(f) == 2
    assert os.environ["A_KEY"] == "one"
    assert os.environ["B_KEY"] == "two words"
    assert "C_KEY" not in os.environ
    assert os.environ["D_KEY"] == "already"
    for k in ("A_KEY", "B_KEY"):
        os.environ.pop(k, None)


def test_dotenv_missing_file_is_fine(tmp_path):
    assert load_dotenv(tmp_path / "nope.env") == 0
