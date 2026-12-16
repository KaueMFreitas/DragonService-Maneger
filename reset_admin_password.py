
"""Redefine a senha de um administrador sem apagar dados."""
import sqlite3
from datetime import datetime
from getpass import getpass
from pathlib import Path

from app import app
from extensions import db
from models import User


def reset_admin_password():
    with app.app_context():
        # Confere se o banco utilizado é SQLite.
        if db.engine.url.drivername != "sqlite":
            print("Erro: este procedimento foi preparado para SQLite.")
            return

        db_path = db.engine.url.database

        if not db_path:
            print("Não foi possível identificar o caminho do banco.")
            return

        database = Path(db_path).expanduser().resolve()

        if not database.is_file():
            print(f"Banco não encontrado: {database}")
            return

        # Lista os administradores existentes.
        admins = User.query.filter_by(role="admin").order_by(User.id).all()

        if not admins:
            print("Nenhum administrador encontrado.")
            return

        print("\nAdministradores encontrados:")
        for admin in admins:
            status = "Ativo" if admin.active else "Inativo"
            print(
                f"ID: {admin.id} | "
                f"Usuário: {admin.username} | "
                f"Nome: {admin.display_name} | "
                f"{status}"
            )

        username = input("\nDigite o usuário que deseja recuperar: ").strip()

        admin = User.query.filter_by(
            username=username,
            role="admin"
        ).first()

        if not admin:
            print("Administrador não encontrado.")
            return

        password = getpass("\nDigite a nova senha: ")
        confirmation = getpass("Confirme a nova senha: ")

        if len(password) < 8:
            print("A senha precisa ter pelo menos 8 caracteres.")
            return

        if password != confirmation:
            print("As senhas não coincidem.")
            return

        # Cria backup usando a API de backup do SQLite.
        backup_dir = database.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = backup_dir / f"autoservice_pre_reset_{timestamp}.db"

        try:
            with sqlite3.connect(str(database)) as source:
                with sqlite3.connect(str(backup_file)) as destination:
                    source.backup(destination)

            # Atualiza somente a senha do administrador.
            admin.set_password(password)
            admin.must_change_password = True

            db.session.commit()

            print("\nSenha redefinida com sucesso!")
            print(f"Administrador: {admin.username}")
            print("Será necessário criar uma nova senha após o login.")
            print(f"Backup criado em: {backup_file}")

        except Exception as error:
            db.session.rollback()
            print(f"\nErro ao redefinir senha: {error}")
            print("O backup, se criado, foi preservado.")


if __name__ == "__main__":
    reset_admin_password()
