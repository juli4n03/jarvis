import subprocess

import backup


def test_backup_local(tmp_path):
    cofre = tmp_path / "cofre"
    (cofre / ".obsidian").mkdir(parents=True)
    (cofre / "nota.md").write_text("oi", encoding="utf-8")
    (cofre / ".obsidian" / "workspace.json").write_text("{}", encoding="utf-8")
    backup.preparar(cofre, "", ("Teste", "teste@localhost"))
    assert backup.fazer(cofre, enviar=False) == {"mudados": 2, "grandes": [], "enviado": False}  # nota e .gitignore
    assert backup.fazer(cofre, enviar=False)["mudados"] == 0  # nada mudou
    arquivos = subprocess.run(["git", "-C", str(cofre), "ls-files"], capture_output=True, text=True).stdout
    assert "nota.md" in arquivos and "workspace.json" not in arquivos


def test_ultimo_sem_estado(tmp_path):
    assert backup.ultimo(tmp_path / "nada.json") == 0.0
