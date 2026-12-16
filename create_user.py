"""Cria o primeiro administrador da instalação."""
import re

from app import app
from extensions import db
from models import User


def create_first_admin():
    with app.app_context():
        if User.query.count() > 0:
            print("Já existe usuário cadastrado. Crie novos acessos em Configurações > Usuários.")
            return

        full_name = input("Nome completo do administrador: ").strip()
        username = input("Usuário de acesso: ").strip()
        phone = input("Telefone (opcional): ").strip() or None
        email = input("E-mail (opcional): ").strip() or None
        cpf_text = input("CPF (opcional): ").strip()
        cpf = re.sub(r"\D", "", cpf_text) or None

        if not full_name or not username:
            print("Nome completo e usuário de acesso são obrigatórios.")
            return
        if User.query.filter_by(username=username).first():
            print("Esse usuário já existe.")
            return
        if cpf and User.query.filter_by(cpf=cpf).first():
            print("Esse CPF já está cadastrado.")
            return

        user = User(
            username=username, full_name=full_name, phone=phone,
            email=email, cpf=cpf, role="admin", must_change_password=True
        )
        user.set_password("123456")
        db.session.add(user)
        db.session.commit()
        print("Administrador criado.")
        print("Senha temporária: 123456")
        print("No primeiro login será obrigatório criar uma nova senha.")


if __name__ == "__main__":
    create_first_admin()
