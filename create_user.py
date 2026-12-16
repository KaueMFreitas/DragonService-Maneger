"""Cria o primeiro administrador da instalação."""
from app import app
from extensions import db
from models import User


def create_first_admin():
    with app.app_context():
        if User.query.count() > 0:
            print("Já existe usuário cadastrado. Crie novos acessos na tela Configurações > Usuários.")
            return
        username = input("Nome do primeiro administrador: ").strip()
        if not username:
            print("Informe um nome de usuário.")
            return
        user = User(username=username, role="admin", must_change_password=True)
        user.set_password("123456")
        db.session.add(user)
        db.session.commit()
        print("Administrador criado.")
        print("Senha temporária: 123456")
        print("No primeiro login será obrigatório criar uma nova senha.")


if __name__ == "__main__":
    create_first_admin()
