"""Validação somente de leitura da migração de cargos e permissões.

Execute após iniciar o sistema com DATA_DIR apontando para a cópia de teste.
"""
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from app import app
from extensions import db
from models import User, Role, Permission, RolePermission


def main():
    with app.app_context():
        roles = {role.slug: role for role in Role.query.all()}
        required = {"admin", "gerencia", "vendedor"}
        missing = required - set(roles)
        assert not missing, f"Cargos padrão ausentes: {sorted(missing)}"
        assert all(roles[slug].is_system for slug in required), "Cargo padrão sem proteção."
        assert Permission.query.count() >= 20, "Catálogo de permissões incompleto."
        assert RolePermission.query.count() > 0, "Nenhuma permissão vinculada a cargos."
        users_without_role = User.query.filter(
            User.role != "operador", User.role_id.is_(None)
        ).count()
        assert users_without_role == 0, f"{users_without_role} usuário(s) sem cargo vinculado."
        active_admin = User.query.join(Role, User.role_id == Role.id).filter(
            Role.slug == "admin", User.active.is_(True)
        ).first()
        assert active_admin is not None, "Não existe Administrador ativo."

        connection = db.engine.connect()
        transaction = connection.begin()
        blocked = False
        try:
            connection.execute(text(
                "UPDATE user SET active=0 WHERE id=:user_id"
            ), {"user_id": active_admin.id})
        except DBAPIError:
            blocked = True
        finally:
            transaction.rollback()
            connection.close()
        assert blocked, "A proteção do último Administrador ativo não bloqueou a alteração."
        print("OK: cargos padrão, permissões, vínculos e proteção do último Administrador.")


if __name__ == "__main__":
    main()
