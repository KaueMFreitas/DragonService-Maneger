"""Extensões compartilhadas pela aplicação Flask."""
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect

# Inicializadas em create_app(), evitando criar dependências circulares.
db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()
