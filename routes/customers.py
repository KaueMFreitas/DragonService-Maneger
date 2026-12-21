import re
import uuid
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from sqlalchemy import and_, or_, func
from sqlalchemy.exc import IntegrityError
from models import db, Customer, Vehicle, Sale, Branch
from utils import normalize_document, normalize_identifier
from services.authorization import permission_required, can_access_branch, branch_scope_query, sale_scope_query

bp = Blueprint("customers", __name__, url_prefix="/clientes")


def validate_customer(form, customer_id=None):
    data = {
        "full_name": form.get("full_name", "").strip(),
        "document": normalize_document(form.get("document", "")),
        "phone": form.get("phone", "").strip(),
        "email": form.get("email", "").strip().lower() or None,
    }
    if not data["full_name"]:
        return None, "O nome do cliente é obrigatório."
    if not data["phone"]:
        return None, "O telefone do cliente é obrigatório."
    if data["document"] and len(data["document"]) not in (11, 14):
        return None, "CPF precisa ter 11 dígitos ou CNPJ 14 dígitos. Deixe vazio se não for informado."
    if data["document"]:
        existing = Customer.query.filter_by(document=data["document"]).first()
        if existing and existing.id != customer_id:
            return None, "Já existe um cliente com esse CPF/CNPJ."
    # Compatibilidade com a coluna NOT NULL da primeira versão instalada.
    if not data["document"]:
        data["document"] = f"SEM-DOC-{uuid.uuid4().hex[:16].upper()}"
    return data, None


def validate_vehicle(form, vehicle_id=None):
    data = {
        "model": form.get("model", "").strip(),
        "color": form.get("color", "").strip(),
        "plate": normalize_identifier(form.get("plate", "")) or None,
        "chassis": normalize_identifier(form.get("chassis", "")) or None,
    }
    if not data["model"] or not data["color"]:
        return None, "Modelo e cor do veículo são obrigatórios."
    if not data["plate"] and not data["chassis"]:
        return None, "Informe pelo menos a placa ou o chassi."
    if data["plate"]:
        found = Vehicle.query.filter_by(plate=data["plate"]).first()
        if found and found.id != vehicle_id:
            return None, "Essa placa já está cadastrada."
    if data["chassis"]:
        found = Vehicle.query.filter_by(chassis=data["chassis"]).first()
        if found and found.id != vehicle_id:
            return None, "Esse chassi já está cadastrado."
    return data, None


@bp.route("/")
@permission_required("customers.view")
def list_customers():
    search_id = request.args.get("id", "").strip()
    search_name = request.args.get("name", "").strip()
    search_phone = request.args.get("phone", "").strip()
    search_document = request.args.get("document", "").strip()
    search_branch = request.args.get("branch", "").strip()
    branches = [
        branch for branch in Branch.query.filter_by(is_active=True).order_by(Branch.name).all()
        if can_access_branch(branch.id)
    ]
    allowed_branch_ids = {branch.id for branch in branches}
    selected_branch_id = (
        int(search_branch)
        if search_branch.isdigit() and int(search_branch) in allowed_branch_ids
        else None
    )
    if selected_branch_id is None:
        search_branch = ""
    query = Customer.query
    if selected_branch_id is not None:
        query = query.filter(Customer.sales.any(
            (Sale.responsible_branch_id == selected_branch_id)
            | (and_(Sale.responsible_branch_id.is_(None), Sale.origin_branch_id == selected_branch_id))
        ))

    if search_id:
        if search_id.isdigit():
            query = query.filter(Customer.id == int(search_id))
        else:
            query = query.filter((Customer.id == -1))

    if search_name:
        query = query.filter(Customer.full_name.ilike(f"%{search_name}%"))

    if search_phone:
        phone_digits = func.replace(
            func.replace(
                func.replace(func.replace(Customer.phone, "(", ""), ")", ""),
                "-", "",
            ),
            " ", "",
        )
        clean_phone = normalize_document(search_phone)
        query = query.filter(
            or_(
                Customer.phone.ilike(f"%{search_phone}%"),
                phone_digits.ilike(f"%{clean_phone}%") if clean_phone else (Customer.id == -1),
            )
        )

    if search_document:
        clean_document = normalize_document(search_document)
        if clean_document:
            query = query.filter(Customer.document.ilike(f"%{clean_document}%"))
        else:
            query = query.filter(Customer.document.ilike(f"%{search_document}%"))

    page = max(request.args.get("page", 1, type=int) or 1, 1)
    if request.args.get("reset_page") == "1":
        page = 1
    pagination = query.order_by(Customer.full_name.asc(), Customer.id.asc()).paginate(
        page=page, per_page=15, error_out=False
    )
    if pagination.pages and page > pagination.pages:
        pagination = query.order_by(Customer.full_name.asc(), Customer.id.asc()).paginate(
            page=pagination.pages, per_page=15, error_out=False
        )
    customers = pagination.items
    customer_ids = [customer.id for customer in customers]
    sales_by_customer = {}
    if customer_ids:
        scoped_sales = branch_scope_query(Sale.query.filter(Sale.customer_id.in_(customer_ids))).all()
        for sale in scoped_sales:
            branch = sale.responsible_branch or sale.origin_branch
            if branch:
                sales_by_customer.setdefault(sale.customer_id, set()).add(branch.name)
    customer_branches = {
        customer.id: ", ".join(sorted(sales_by_customer.get(customer.id, set()))) or "—"
        for customer in customers
    }
    has_search = any((search_id, search_name, search_phone, search_document, search_branch))
    return render_template(
        "customers.html",
        customers=customers,
        search_id=search_id,
        search_name=search_name,
        search_phone=search_phone,
        search_document=search_document,
        search_branch=search_branch, branches=branches,
        customer_branches=customer_branches,
        pagination=pagination,
        has_search=has_search,
    )


@bp.route("/novo", methods=["GET", "POST"])
@permission_required("customers.create")
def new_customer():
    if request.method == "POST":
        data, error = validate_customer(request.form)
        vehicle_fields = ("model", "color", "plate", "chassis")
        has_vehicle = any(request.form.get(key, "").strip() for key in vehicle_fields)
        vehicle_data = None
        if not error and has_vehicle:
            vehicle_data, error = validate_vehicle(request.form)
        if error:
            flash(error, "danger")
            return render_template("customer_form.html", customer=None, form_data=request.form)
        customer = Customer(**data)
        if vehicle_data:
            customer.vehicles.append(Vehicle(**vehicle_data))
        db.session.add(customer)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Não foi possível salvar. Verifique documento, placa e chassi.", "danger")
            return render_template("customer_form.html", customer=None, form_data=request.form)
        flash("Cliente cadastrado com sucesso.", "success")
        return redirect(url_for("customers.detail", customer_id=customer.id))
    return render_template("customer_form.html", customer=None, form_data={})


@bp.route("/<int:customer_id>")
@permission_required("customers.view")
def detail(customer_id):
    customer = db.get_or_404(Customer, customer_id)
    customer_sales = (
        sale_scope_query(Sale.query.filter(Sale.customer_id == customer.id), current_user)
        .order_by(Sale.purchase_date.desc(), Sale.created_at.desc(), Sale.id.desc())
        .all()
    )
    last_sale = (
        sale_scope_query(Sale.query.filter(
            Sale.customer_id == customer.id,
            Sale.status != "cancelled",
            or_(Sale.status == "sold", Sale.sold_at.isnot(None)),
        ), current_user)
        .order_by(func.coalesce(Sale.sold_at, Sale.created_at).desc(), Sale.created_at.desc(), Sale.id.desc())
        .first()
    )
    last_seller_name = last_sale.seller.display_name if last_sale and last_sale.seller else None
    last_seller_date = (
        (last_sale.sold_at.date() if last_sale.sold_at else last_sale.purchase_date)
        if last_sale else None
    )
    return render_template(
        "customer_detail.html",
        customer=customer,
        customer_sales=customer_sales,
        last_seller_sale=last_sale,
        last_seller_name=last_seller_name,
        last_seller_date=last_seller_date,
    )


@bp.route("/<int:customer_id>/editar", methods=["GET", "POST"])
@permission_required("customers.edit")
def edit_customer(customer_id):
    customer = db.get_or_404(Customer, customer_id)
    if request.method == "POST":
        data, error = validate_customer(request.form, customer_id)
        if error:
            flash(error, "danger")
            return render_template("customer_form.html", customer=customer, form_data=request.form)
        for key, value in data.items():
            setattr(customer, key, value)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Não foi possível atualizar os dados. Confira CPF/CNPJ.", "danger")
            return render_template("customer_form.html", customer=customer, form_data=request.form)
        flash("Cadastro atualizado.", "success")
        return redirect(url_for("customers.detail", customer_id=customer.id))
    return render_template("customer_form.html", customer=customer, form_data={})


@bp.route("/<int:customer_id>/veiculos/novo", methods=["POST"])
@permission_required("vehicles.create")
def new_vehicle(customer_id):
    customer = db.get_or_404(Customer, customer_id)
    data, error = validate_vehicle(request.form)
    if error:
        flash(error, "danger")
    else:
        customer.vehicles.append(Vehicle(**data))
        try:
            db.session.commit()
            flash("Veículo adicionado ao cliente.", "success")
        except IntegrityError:
            db.session.rollback()
            flash("Placa ou chassi já cadastrado.", "danger")
    return redirect(url_for("customers.detail", customer_id=customer.id))


@bp.route("/veiculos/<int:vehicle_id>/editar", methods=["GET", "POST"])
@permission_required("vehicles.edit")
def edit_vehicle(vehicle_id):
    vehicle = db.get_or_404(Vehicle, vehicle_id)
    if request.method == "POST":
        data, error = validate_vehicle(request.form, vehicle_id)
        if error:
            flash(error, "danger")
        else:
            for key, value in data.items():
                setattr(vehicle, key, value)
            try:
                db.session.commit()
                flash("Veículo atualizado.", "success")
                return redirect(url_for("customers.detail", customer_id=vehicle.customer_id))
            except IntegrityError:
                db.session.rollback()
                flash("Placa ou chassi já cadastrado.", "danger")
        return render_template("vehicle_form.html", vehicle=vehicle, form_data=request.form)
    return render_template("vehicle_form.html", vehicle=vehicle, form_data={})
