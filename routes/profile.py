from pathlib import Path
from uuid import uuid4
from io import BytesIO
from PIL import Image
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, send_from_directory, abort
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from models import db

bp = Blueprint("profile", __name__)
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


def valid_image(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS


@bp.route("/minha-conta", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "update_contact":
            # O próprio usuário pode atualizar somente telefone e e-mail.
            current_user.phone = request.form.get("phone", "").strip() or None
            current_user.email = request.form.get("email", "").strip() or None
            db.session.commit()
            flash("Telefone e e-mail atualizados.", "success")
            return redirect(url_for("profile.account"))

        image = request.files.get("profile_photo")
        if image and image.filename:
            if not valid_image(image.filename):
                flash("Use uma imagem PNG, JPG ou WEBP.", "danger")
                return redirect(url_for("profile.account"))
            ext = secure_filename(image.filename).rsplit(".", 1)[1].lower()
            try:
                check = Image.open(BytesIO(image.read()))
                if check.width > 6000 or check.height > 6000:
                    raise ValueError("Imagem muito grande")
                check.verify()
                image.seek(0)
            except Exception:
                flash("O arquivo selecionado não parece ser uma imagem válida.", "danger")
                return redirect(url_for("profile.account"))
            filename = f"user_{current_user.id}_{uuid4().hex}.{ext}"
            folder = Path(current_app.config["PROFILE_UPLOAD_DIR"])
            folder.mkdir(parents=True, exist_ok=True)
            image.save(folder / filename)
            current_user.profile_photo = filename
            db.session.commit()
            flash("Foto de perfil atualizada.", "success")
            return redirect(url_for("profile.account"))
        flash("Selecione uma imagem para atualizar a foto.", "warning")
    return render_template("account.html")


@bp.route("/minha-foto")
@login_required
def profile_photo():
    if not current_user.profile_photo:
        abort(404)
    return send_from_directory(current_app.config["PROFILE_UPLOAD_DIR"], current_user.profile_photo, max_age=3600)


@bp.route("/alterar-senha", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirm_password", "")
        if not current_user.check_password(current_password):
            flash("A senha atual está incorreta.", "danger")
        elif len(new_password) < 8:
            flash("A nova senha precisa ter pelo menos 8 caracteres.", "danger")
        elif new_password != confirmation:
            flash("A confirmação não corresponde à nova senha.", "danger")
        elif new_password == "123456":
            flash("Escolha uma senha diferente da senha temporária.", "danger")
        else:
            current_user.set_password(new_password)
            current_user.must_change_password = False
            db.session.commit()
            flash("Senha alterada com sucesso.", "success")
            return redirect(url_for("dashboard.index"))
    return render_template("change_password.html")
