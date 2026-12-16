"""Cria um backup dos dados do DragonServiceManeger sem parar o servidor.

O banco SQLite é copiado pela API de backup nativa do SQLite. Fotos e documentos
são incluídos no ZIP. A pasta backups fica fora do repositório Git.
"""
from datetime import datetime
from pathlib import Path
import sqlite3
import tempfile
import zipfile

from app import app


def add_folder_to_zip(archive, folder, archive_prefix):
    """Adiciona os arquivos de uma pasta ao ZIP, preservando subpastas."""
    folder = Path(folder)
    if not folder.exists():
        return
    for file_path in folder.rglob("*"):
        if file_path.is_file():
            relative = file_path.relative_to(folder)
            archive_name = Path(archive_prefix) / relative
            archive.write(file_path, archive_name.as_posix())


def create_backup():
    """Gera um arquivo ZIP com banco, fotos de perfil e documentos."""
    database_path = Path(app.config["DATABASE_PATH"])
    backup_dir = Path(app.config["BACKUPS_DIR"])
    profile_dir = Path(app.config["PROFILE_UPLOAD_DIR"])
    documents_dir = Path(app.config["DOCUMENTS_DIR"])

    if not database_path.exists():
        raise FileNotFoundError(
            f"Banco não encontrado em {database_path}. Inicie o sistema primeiro."
        )

    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    output_file = backup_dir / f"DragonServiceManeger_backup_{timestamp}.zip"

    # Usa uma cópia consistente do SQLite, mesmo que o servidor esteja em execução.
    with tempfile.TemporaryDirectory(prefix="dsm_backup_") as temporary_folder:
        snapshot_path = Path(temporary_folder) / "autoservice.db"
        # Fechamento explícito das conexões: no Windows, o gerenciador de
        # contexto do sqlite3 não fecha a conexão, apenas faz commit/rollback.
        # O fechamento evita bloqueios quando o TemporaryDirectory for removido.
        source = sqlite3.connect(str(database_path))
        try:
            destination = sqlite3.connect(str(snapshot_path))
            try:
                source.backup(destination)
                destination.commit()
            finally:
                destination.close()
        finally:
            source.close()

        with zipfile.ZipFile(output_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot_path, "database/autoservice.db")
            add_folder_to_zip(archive, profile_dir, "uploads/profiles")
            add_folder_to_zip(archive, documents_dir, "documents")
            archive.writestr(
                "LEIA-ME.txt",
                "Backup do DragonServiceManeger.\n"
                "Inclui o banco SQLite, fotos de perfil e documentos.\n"
                "O arquivo .env não é incluído por conter segredos.\n"
                "Mantenha este ZIP em local privado e protegido.\n"
            )

    print("Backup concluído com sucesso:")
    print(output_file)
    print("Guarde uma cópia em outro dispositivo/local seguro.")
    print("O arquivo .env deve ser guardado separadamente, sem compartilhá-lo no GitHub.")
    return output_file


if __name__ == "__main__":
    create_backup()
