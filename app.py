"""Ponto de entrada e configuração principal do DragonServiceManeger."""
import os
from pathlib import Path
from dotenv import load_dotenv
from flask import Flask, render_template, redirect, url_for, abort, request
from flask_login import current_user, logout_user
from sqlalchemy import inspect, text

from extensions import db, login_manager, csrf
from models import User
from routes.auth import bp as auth_bp
from routes.profile import bp as profile_bp
from routes.dashboard import bp as dashboard_bp
from routes.customers import bp as customers_bp
from routes.sales import bp as sales_bp
from routes.finance import bp as finance_bp
from routes.admin import bp as admin_bp

BASE_DIR = Path(__file__).resolve().parent


def migrate_legacy_database():
    """Adiciona colunas novas ao banco das etapas anteriores sem apagar dados."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "user" in tables:
        columns = {c["name"] for c in inspector.get_columns("user")}
        with db.engine.begin() as connection:
            if "role" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'vendedor'"))
                connection.execute(text("UPDATE user SET role='admin' WHERE id=(SELECT MIN(id) FROM user)"))
            if "active" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN active BOOLEAN NOT NULL DEFAULT 1"))
            if "must_change_password" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT 0"))
            if "profile_photo" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN profile_photo VARCHAR(255)"))


def create_app():
    load_dotenv(BASE_DIR / ".env")
    app = Flask(__name__)
    database_path = (BASE_DIR / "instance" / "autoservice.db").resolve().as_posix()
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY", "chave-temporaria-apenas-para-desenvolvimento"),
        SQLALCHEMY_DATABASE_URI="sqlite:///" + database_path,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("FLASK_ENV") == "production",
        MAX_CONTENT_LENGTH=3 * 1024 * 1024,
    )
    (BASE_DIR / "instance" / "documents").mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "static" / "uploads" / "profiles").mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Faça login para acessar o sistema."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    app.register_blueprint(auth_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(sales_bp)
    app.register_blueprint(finance_bp)
    app.register_blueprint(admin_bp)

    @app.before_request
    def force_first_password_change():
        """Usuário criado/resetado com senha temporária só acessa troca de senha."""
        if current_user.is_authenticated and not current_user.is_active:
            logout_user()
            return redirect(url_for("auth.login"))
        if current_user.is_authenticated and current_user.must_change_password:
            allowed = {"profile.change_password", "auth.logout", "static"}
            if request.endpoint not in allowed:
                return redirect(url_for("profile.change_password"))

    @app.context_processor
    def inject_globals():
        return {"current_year": __import__("datetime").date.today().year}

    @app.template_filter("brl")
    def brl_filter(value):
        number = float(value or 0)
        return "R$ {:,.2f}".format(number).replace(",", "X").replace(".", ",").replace("X", ".")

    @app.template_filter("date_br")
    def date_br(value):
        return value.strftime("%d/%m/%Y") if value else "—"

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("403.html"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404

    @app.errorhandler(413)
    def file_too_large(_error):
        return "A imagem excede o limite de 3 MB.", 413

    with app.app_context():
        migrate_legacy_database()
        db.create_all()

    return app


app = create_app()

if __name__ == "__main__":
    # Waitress atende celulares/tablets na mesma rede local com o computador servidor.
    # Para acessar de outros aparelhos, use o IPv4 deste computador e a porta 5000.
    from waitress import serve
    print("DragonServiceManeger disponível na porta 5000.")
    serve(app, host="0.0.0.0", port=5000)
