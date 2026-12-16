from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
from mysql.connector import IntegrityError
from werkzeug.security import check_password_hash
from database import DB_CONFIG
from datetime import date
import os

app = Flask(__name__)
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "blood-bank-development-secret-change-before-deployment"
)


def get_db_connection():
    return mysql.connector.connect(**DB_CONFIG)


def admin_required():
    return "admin_id" in session


@app.route("/")
def home():
    if admin_required():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


# ==========================================
# ADMIN LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email")
        password = request.form.get("password")

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM admins WHERE email = %s",
            (email,)
        )
        admin = cursor.fetchone()

        cursor.close()
        connection.close()

        if admin and check_password_hash(admin["password_hash"], password):
            session["admin_id"] = admin["admin_id"]
            session["admin_name"] = admin["full_name"]
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


# ==========================================
# DASHBOARD
# ==========================================

@app.route("/dashboard")
def dashboard():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("SELECT COUNT(*) AS total FROM donors")
    total_donors = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM donations")
    total_donations = cursor.fetchone()["total"]

    cursor.execute("""
        SELECT COUNT(*) AS total
        FROM blood_inventory
        WHERE unit_status = 'Available'
        AND screening_status = 'Passed'
        AND expires_at >= CURDATE()
    """)
    available_units = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM hospitals")
    total_hospitals = cursor.fetchone()["total"]

    cursor.execute("""
        SELECT COUNT(*) AS total
        FROM blood_requests
        WHERE request_status = 'Pending'
    """)
    pending_requests = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM distributions")
    total_distributions = cursor.fetchone()["total"]

    cursor.close()
    connection.close()

    return render_template(
        "dashboard.html",
        total_donors=total_donors,
        total_donations=total_donations,
        available_units=available_units,
        total_hospitals=total_hospitals,
        pending_requests=pending_requests,
        total_distributions=total_distributions,
        admin_name=session.get("admin_name")
    )


# ==========================================
# DONOR MANAGEMENT
# ==========================================

@app.route("/donors")
def donors():
    if not admin_required():
        return redirect(url_for("login"))

    search = request.args.get("search", "").strip()
    selected_group = request.args.get("blood_group", "").strip()

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    sql = """
        SELECT
            d.donor_id,
            d.full_name,
            d.gender,
            d.phone,
            d.email,
            bg.group_code
        FROM donors d
        INNER JOIN blood_groups bg
            ON d.blood_group_id = bg.blood_group_id
        WHERE 1 = 1
    """

    parameters = []

    if search:
        sql += """
            AND (
                d.full_name LIKE %s
                OR d.phone LIKE %s
            )
        """
        search_value = "%" + search + "%"
        parameters.extend([search_value, search_value])

    if selected_group:
        sql += " AND bg.group_code = %s"
        parameters.append(selected_group)

    sql += " ORDER BY d.donor_id DESC"

    cursor.execute(sql, tuple(parameters))
    donor_list = cursor.fetchall()

    cursor.execute(
        "SELECT * FROM blood_groups ORDER BY blood_group_id"
    )
    blood_groups = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "donors.html",
        donors=donor_list,
        blood_groups=blood_groups,
        search=search,
        selected_group=selected_group,
        admin_name=session.get("admin_name")
    )


@app.route("/add-donor", methods=["GET", "POST"])
def add_donor():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute(
        "SELECT * FROM blood_groups ORDER BY blood_group_id"
    )
    blood_groups = cursor.fetchall()

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        dob_text = request.form.get("date_of_birth", "")
        gender = request.form.get("gender", "")
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip() or None
        address = request.form.get("address", "").strip()
        blood_group_id = request.form.get("blood_group_id", "")

        try:
            dob = date.fromisoformat(dob_text)

            if dob > date.today():
                flash("Date of birth cannot be in the future.", "error")
            elif not full_name or not phone or not blood_group_id:
                flash("Please fill in all required fields.", "error")
            elif gender not in ["Male", "Female", "Other"]:
                flash("Please select a valid gender.", "error")
            else:
                cursor.execute("""
                    INSERT INTO donors
                    (full_name, date_of_birth, gender, phone,
                     email, address, blood_group_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (
                    full_name, dob, gender, phone,
                    email, address, blood_group_id
                ))

                connection.commit()
                cursor.close()
                connection.close()

                flash("Donor registered successfully!", "success")
                return redirect(url_for("donors"))

        except ValueError:
            flash("Please enter a valid date of birth.", "error")
        except IntegrityError:
            connection.rollback()
            flash("This email address is already registered.", "error")

    cursor.close()
    connection.close()

    return render_template(
        "add_donor.html",
        blood_groups=blood_groups,
        today=date.today().isoformat(),
        admin_name=session.get("admin_name")
    )


@app.route("/edit-donor/<int:donor_id>", methods=["GET", "POST"])
def edit_donor(donor_id):
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT *
        FROM donors
        WHERE donor_id = %s
    """, (donor_id,))

    donor = cursor.fetchone()

    if not donor:
        cursor.close()
        connection.close()
        flash("Donor not found.", "error")
        return redirect(url_for("donors"))

    cursor.execute("""
        SELECT *
        FROM blood_groups
        ORDER BY blood_group_id
    """)
    blood_groups = cursor.fetchall()

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        dob_text = request.form.get("date_of_birth", "")
        gender = request.form.get("gender", "")
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip() or None
        address = request.form.get("address", "").strip()
        blood_group_id = request.form.get("blood_group_id", "")

        try:
            dob = date.fromisoformat(dob_text)

            if dob > date.today():
                flash("Date of birth cannot be in the future.", "error")
            elif not full_name or not phone or not blood_group_id:
                flash("Please fill in all required fields.", "error")
            elif gender not in ["Male", "Female", "Other"]:
                flash("Please select a valid gender.", "error")
            else:
                cursor.execute("""
                    UPDATE donors
                    SET full_name = %s,
                        date_of_birth = %s,
                        gender = %s,
                        phone = %s,
                        email = %s,
                        address = %s,
                        blood_group_id = %s
                    WHERE donor_id = %s
                """, (
                    full_name, dob, gender, phone,
                    email, address, blood_group_id, donor_id
                ))

                connection.commit()
                cursor.close()
                connection.close()

                flash("Donor details updated successfully!", "success")
                return redirect(url_for("donors"))

        except ValueError:
            flash("Please enter a valid date of birth.", "error")
        except IntegrityError:
            connection.rollback()
            flash("This email address is already used by another donor.", "error")

        cursor.execute("""
            SELECT *
            FROM donors
            WHERE donor_id = %s
        """, (donor_id,))
        donor = cursor.fetchone()

    cursor.close()
    connection.close()

    return render_template(
        "edit_donor.html",
        donor=donor,
        blood_groups=blood_groups,
        today=date.today().isoformat(),
        admin_name=session.get("admin_name")
    )


@app.route("/delete-donor/<int:donor_id>", methods=["POST"])
def delete_donor(donor_id):
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT COUNT(*)
            FROM donations
            WHERE donor_id = %s
        """, (donor_id,))

        donation_count = cursor.fetchone()[0]

        if donation_count > 0:
            flash(
                "This donor cannot be deleted because donation records are linked to this donor.",
                "error"
            )
        else:
            cursor.execute("""
                DELETE FROM donors
                WHERE donor_id = %s
            """, (donor_id,))

            connection.commit()

            if cursor.rowcount > 0:
                flash("Donor deleted successfully!", "success")
            else:
                flash("Donor not found.", "error")

    except IntegrityError:
        connection.rollback()
        flash(
            "This donor is linked to other records and cannot be deleted.",
            "error"
        )

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("donors"))


# ==========================================
# DONATION MANAGEMENT
# ==========================================

@app.route("/donations")
def donations():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT
            dn.donation_id,
            d.full_name,
            bg.group_code,
            dn.donation_date,
            dn.volume_ml,
            dn.donation_status,
            dn.notes
        FROM donations dn
        INNER JOIN donors d
            ON dn.donor_id = d.donor_id
        INNER JOIN blood_groups bg
            ON dn.blood_group_id = bg.blood_group_id
        ORDER BY dn.donation_id DESC
    """)

    donation_list = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "donations.html",
        donations=donation_list,
        admin_name=session.get("admin_name")
    )


@app.route("/add-donation", methods=["GET", "POST"])
def add_donation():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT
            d.donor_id,
            d.full_name,
            bg.group_code
        FROM donors d
        INNER JOIN blood_groups bg
            ON d.blood_group_id = bg.blood_group_id
        ORDER BY d.full_name
    """)

    donor_list = cursor.fetchall()

    if request.method == "POST":
        donor_id_text = request.form.get("donor_id", "")
        donation_date_text = request.form.get("donation_date", "")
        volume_text = request.form.get("volume_ml", "")
        donation_status = request.form.get("donation_status", "")
        notes = request.form.get("notes", "").strip()

        try:
            donor_id = int(donor_id_text)
            volume_ml = int(volume_text)
            donation_date = date.fromisoformat(donation_date_text)

            if donation_date > date.today():
                flash("Donation date cannot be in the future.", "error")
            elif volume_ml <= 0 or volume_ml > 1000:
                flash("Please enter a valid donation volume.", "error")
            elif donation_status not in [
                "Collected", "Rejected", "Cancelled"
            ]:
                flash("Please select a valid donation status.", "error")
            else:
                cursor.execute("""
                    SELECT blood_group_id
                    FROM donors
                    WHERE donor_id = %s
                """, (donor_id,))

                donor = cursor.fetchone()

                if not donor:
                    flash("Selected donor does not exist.", "error")
                else:
                    cursor.execute("""
                        INSERT INTO donations
                        (
                            donor_id,
                            blood_group_id,
                            donation_date,
                            volume_ml,
                            donation_status,
                            notes
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                    """, (
                        donor_id,
                        donor["blood_group_id"],
                        donation_date,
                        volume_ml,
                        donation_status,
                        notes or None
                    ))

                    connection.commit()
                    cursor.close()
                    connection.close()

                    flash("Donation recorded successfully!", "success")
                    return redirect(url_for("donations"))

        except ValueError:
            flash("Please enter valid donation details.", "error")
        except IntegrityError:
            connection.rollback()
            flash("Unable to save the donation. Please check the details.", "error")

    cursor.close()
    connection.close()

    return render_template(
        "add_donation.html",
        donors=donor_list,
        today=date.today().isoformat(),
        admin_name=session.get("admin_name")
    )


# ==========================================
# BLOOD INVENTORY MANAGEMENT
# ==========================================

@app.route("/inventory")
def inventory():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT
            bi.unit_id,
            bi.unit_code,
            d.full_name,
            bg.group_code,
            bi.collected_at,
            bi.expires_at,
            bi.screening_status,
            bi.unit_status
        FROM blood_inventory bi
        INNER JOIN donations dn
            ON bi.donation_id = dn.donation_id
        INNER JOIN donors d
            ON dn.donor_id = d.donor_id
        INNER JOIN blood_groups bg
            ON dn.blood_group_id = bg.blood_group_id
        ORDER BY bi.unit_id DESC
    """)

    inventory_list = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "inventory.html",
        inventory=inventory_list,
        admin_name=session.get("admin_name")
    )


@app.route("/add-inventory-unit", methods=["GET", "POST"])
def add_inventory_unit():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT
            dn.donation_id,
            dn.donation_date,
            d.full_name,
            bg.group_code
        FROM donations dn
        INNER JOIN donors d
            ON dn.donor_id = d.donor_id
        INNER JOIN blood_groups bg
            ON dn.blood_group_id = bg.blood_group_id
        LEFT JOIN blood_inventory bi
            ON dn.donation_id = bi.donation_id
        WHERE dn.donation_status = 'Collected'
        AND bi.unit_id IS NULL
        ORDER BY dn.donation_date DESC
    """)

    eligible_donations = cursor.fetchall()

    if request.method == "POST":
        donation_id_text = request.form.get("donation_id", "").strip()
        unit_code = request.form.get("unit_code", "").strip()
        expiry_text = request.form.get("expires_at", "").strip()

        try:
            donation_id = int(donation_id_text)
            expiry_date = date.fromisoformat(expiry_text)

            cursor.execute("""
                SELECT donation_date, donation_status
                FROM donations
                WHERE donation_id = %s
            """, (donation_id,))

            donation = cursor.fetchone()

            if not donation:
                flash("Selected donation does not exist.", "error")
            elif donation["donation_status"] != "Collected":
                flash("Only collected donations can be added to inventory.", "error")
            elif not unit_code:
                flash("Please enter a unit code.", "error")
            elif expiry_date <= donation["donation_date"]:
                flash("Expiry date must be after the collection date.", "error")
            elif expiry_date < date.today():
                flash("An already expired blood unit cannot be added.", "error")
            else:
                cursor.execute("""
                    SELECT unit_id
                    FROM blood_inventory
                    WHERE donation_id = %s
                """, (donation_id,))

                existing_unit = cursor.fetchone()

                if existing_unit:
                    flash(
                        "This donation already has a blood unit in inventory.",
                        "error"
                    )
                else:
                    cursor.execute("""
                        INSERT INTO blood_inventory
                        (
                            unit_code,
                            donation_id,
                            collected_at,
                            expires_at,
                            screening_status,
                            unit_status
                        )
                        VALUES (%s, %s, %s, %s, 'Pending', 'Quarantined')
                    """, (
                        unit_code,
                        donation_id,
                        donation["donation_date"],
                        expiry_date
                    ))

                    connection.commit()
                    cursor.close()
                    connection.close()

                    flash(
                        "Blood unit added successfully. It is quarantined until screening is passed.",
                        "success"
                    )
                    return redirect(url_for("inventory"))

        except ValueError:
            flash("Please enter valid inventory details.", "error")
        except IntegrityError:
            connection.rollback()
            flash(
                "Unable to add the unit. The unit code may already exist.",
                "error"
            )

    cursor.close()
    connection.close()

    return render_template(
        "add_inventory_unit.html",
        donations=eligible_donations,
        today=date.today().isoformat(),
        admin_name=session.get("admin_name")
    )


@app.route("/update-inventory/<int:unit_id>", methods=["POST"])
def update_inventory(unit_id):
    if not admin_required():
        return redirect(url_for("login"))

    screening_status = request.form.get("screening_status", "")

    if screening_status not in ["Pending", "Passed", "Failed"]:
        flash("Please select a valid screening status.", "error")
        return redirect(url_for("inventory"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT unit_id, expires_at, unit_status
        FROM blood_inventory
        WHERE unit_id = %s
    """, (unit_id,))

    unit = cursor.fetchone()

    if not unit:
        cursor.close()
        connection.close()
        flash("Blood unit not found.", "error")
        return redirect(url_for("inventory"))

    if unit["unit_status"] == "Issued":
        cursor.close()
        connection.close()
        flash("An issued blood unit cannot be modified.", "error")
        return redirect(url_for("inventory"))

    if unit["expires_at"] < date.today():
        new_unit_status = "Expired"
    elif screening_status == "Passed":
        new_unit_status = "Available"
    else:
        new_unit_status = "Quarantined"

    cursor.execute("""
        UPDATE blood_inventory
        SET screening_status = %s,
            unit_status = %s
        WHERE unit_id = %s
    """, (screening_status, new_unit_status, unit_id))

    connection.commit()
    cursor.close()
    connection.close()

    if new_unit_status == "Available":
        flash("Screening passed. Blood unit is now available.", "success")
    elif new_unit_status == "Expired":
        flash("Blood unit has expired and cannot be issued.", "error")
    elif screening_status == "Failed":
        flash("Screening failed. Blood unit remains quarantined.", "error")
    else:
        flash("Screening status updated. Blood unit remains quarantined.", "success")

    return redirect(url_for("inventory"))


# ==========================================
# HOSPITAL MANAGEMENT
# ==========================================

@app.route("/hospitals")
def hospitals():
    if not admin_required():
        return redirect(url_for("login"))

    search = request.args.get("search", "").strip()

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    sql = """
        SELECT
            hospital_id,
            hospital_name,
            contact_person,
            phone,
            email,
            address
        FROM hospitals
        WHERE 1 = 1
    """

    parameters = []

    if search:
        search_value = "%" + search + "%"
        sql += """
            AND (
                hospital_name LIKE %s
                OR contact_person LIKE %s
                OR phone LIKE %s
                OR email LIKE %s
            )
        """
        parameters.extend([
            search_value, search_value, search_value, search_value
        ])

    sql += " ORDER BY hospital_id DESC"

    cursor.execute(sql, tuple(parameters))
    hospital_list = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "hospitals.html",
        hospitals=hospital_list,
        search=search,
        admin_name=session.get("admin_name")
    )


@app.route("/add-hospital", methods=["GET", "POST"])
def add_hospital():
    if not admin_required():
        return redirect(url_for("login"))

    if request.method == "POST":
        hospital_name = request.form.get("hospital_name", "").strip()
        contact_person = request.form.get("contact_person", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip() or None
        address = request.form.get("address", "").strip()

        if not hospital_name or not phone:
            flash("Hospital name and phone number are required.", "error")
        else:
            connection = get_db_connection()
            cursor = connection.cursor()

            try:
                cursor.execute("""
                    INSERT INTO hospitals
                    (hospital_name, contact_person, phone, email, address)
                    VALUES (%s, %s, %s, %s, %s)
                """, (
                    hospital_name,
                    contact_person or None,
                    phone,
                    email,
                    address or None
                ))

                connection.commit()
                flash("Hospital registered successfully!", "success")
                return redirect(url_for("hospitals"))

            except IntegrityError:
                connection.rollback()
                flash("Unable to register this hospital. Please check the details.", "error")

            finally:
                cursor.close()
                connection.close()

    return render_template(
        "add_hospital.html",
        admin_name=session.get("admin_name")
    )


@app.route("/edit-hospital/<int:hospital_id>", methods=["GET", "POST"])
def edit_hospital(hospital_id):
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT *
        FROM hospitals
        WHERE hospital_id = %s
    """, (hospital_id,))

    hospital = cursor.fetchone()

    if not hospital:
        cursor.close()
        connection.close()
        flash("Hospital not found.", "error")
        return redirect(url_for("hospitals"))

    if request.method == "POST":
        hospital_name = request.form.get("hospital_name", "").strip()
        contact_person = request.form.get("contact_person", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip() or None
        address = request.form.get("address", "").strip()

        if not hospital_name or not phone:
            flash("Hospital name and phone number are required.", "error")
        else:
            try:
                cursor.execute("""
                    UPDATE hospitals
                    SET hospital_name = %s,
                        contact_person = %s,
                        phone = %s,
                        email = %s,
                        address = %s
                    WHERE hospital_id = %s
                """, (
                    hospital_name,
                    contact_person or None,
                    phone,
                    email,
                    address or None,
                    hospital_id
                ))

                connection.commit()
                cursor.close()
                connection.close()

                flash("Hospital details updated successfully!", "success")
                return redirect(url_for("hospitals"))

            except IntegrityError:
                connection.rollback()
                flash("Unable to update hospital details.", "error")

    cursor.close()
    connection.close()

    return render_template(
        "edit_hospital.html",
        hospital=hospital,
        admin_name=session.get("admin_name")
    )


@app.route("/delete-hospital/<int:hospital_id>", methods=["POST"])
def delete_hospital(hospital_id):
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT COUNT(*)
            FROM blood_requests
            WHERE hospital_id = %s
        """, (hospital_id,))

        request_count = cursor.fetchone()[0]

        if request_count > 0:
            flash(
                "This hospital cannot be deleted because blood requests are linked to it.",
                "error"
            )
        else:
            cursor.execute("""
                DELETE FROM hospitals
                WHERE hospital_id = %s
            """, (hospital_id,))

            connection.commit()

            if cursor.rowcount > 0:
                flash("Hospital deleted successfully!", "success")
            else:
                flash("Hospital not found.", "error")

    except IntegrityError:
        connection.rollback()
        flash(
            "This hospital is linked to other records and cannot be deleted.",
            "error"
        )

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("hospitals"))


# ==========================================
# BLOOD REQUEST MANAGEMENT
# ==========================================

@app.route("/requests")
def blood_requests():
    if not admin_required():
        return redirect(url_for("login"))

    search = request.args.get("search", "").strip()
    selected_status = request.args.get("status", "").strip()
    selected_urgency = request.args.get("urgency", "").strip()

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT hospital_id, hospital_name
        FROM hospitals
        ORDER BY hospital_name
    """)
    hospital_list = cursor.fetchall()

    cursor.execute("""
        SELECT blood_group_id, group_code
        FROM blood_groups
        ORDER BY blood_group_id
    """)
    blood_groups = cursor.fetchall()

    sql = """
        SELECT
            br.request_id,
            h.hospital_name,
            bg.group_code,
            br.units_requested,
            br.request_date,
            br.urgency,
            br.request_status
        FROM blood_requests br
        INNER JOIN hospitals h
            ON br.hospital_id = h.hospital_id
        INNER JOIN blood_groups bg
            ON br.blood_group_id = bg.blood_group_id
        WHERE 1 = 1
    """

    parameters = []

    if search:
        search_value = "%" + search + "%"
        sql += """
            AND (
                h.hospital_name LIKE %s
                OR bg.group_code LIKE %s
            )
        """
        parameters.extend([search_value, search_value])

    if selected_status in [
        "Pending", "Approved", "Partially Fulfilled",
        "Fulfilled", "Rejected", "Cancelled"
    ]:
        sql += " AND br.request_status = %s"
        parameters.append(selected_status)

    if selected_urgency in ["Normal", "Urgent", "Emergency"]:
        sql += " AND br.urgency = %s"
        parameters.append(selected_urgency)

    sql += """
        ORDER BY
            FIELD(br.urgency, 'Emergency', 'Urgent', 'Normal'),
            br.request_date DESC,
            br.request_id DESC
    """

    cursor.execute(sql, tuple(parameters))
    request_list = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "requests.html",
        requests=request_list,
        hospitals=hospital_list,
        blood_groups=blood_groups,
        search=search,
        selected_status=selected_status,
        selected_urgency=selected_urgency,
        admin_name=session.get("admin_name")
    )


@app.route("/add-request", methods=["GET", "POST"])
def add_blood_request():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT hospital_id, hospital_name
        FROM hospitals
        ORDER BY hospital_name
    """)
    hospital_list = cursor.fetchall()

    cursor.execute("""
        SELECT blood_group_id, group_code
        FROM blood_groups
        ORDER BY blood_group_id
    """)
    blood_groups = cursor.fetchall()

    if request.method == "POST":
        hospital_id_text = request.form.get("hospital_id", "").strip()
        blood_group_id_text = request.form.get("blood_group_id", "").strip()
        units_text = request.form.get("units_requested", "").strip()
        urgency = request.form.get("urgency", "Normal")

        try:
            hospital_id = int(hospital_id_text)
            blood_group_id = int(blood_group_id_text)
            units_requested = int(units_text)

            if units_requested <= 0:
                flash("Units requested must be greater than zero.", "error")
            elif urgency not in ["Normal", "Urgent", "Emergency"]:
                flash("Please select a valid urgency.", "error")
            else:
                cursor.execute("""
                    SELECT hospital_id
                    FROM hospitals
                    WHERE hospital_id = %s
                """, (hospital_id,))
                hospital = cursor.fetchone()

                cursor.execute("""
                    SELECT blood_group_id
                    FROM blood_groups
                    WHERE blood_group_id = %s
                """, (blood_group_id,))
                group = cursor.fetchone()

                if not hospital:
                    flash("Please select a valid hospital.", "error")
                elif not group:
                    flash("Please select a valid blood group.", "error")
                else:
                    cursor.execute("""
                        INSERT INTO blood_requests
                        (
                            hospital_id,
                            blood_group_id,
                            units_requested,
                            urgency,
                            request_status
                        )
                        VALUES (%s, %s, %s, %s, 'Pending')
                    """, (
                        hospital_id,
                        blood_group_id,
                        units_requested,
                        urgency
                    ))

                    connection.commit()
                    cursor.close()
                    connection.close()

                    flash("Blood request added successfully!", "success")
                    return redirect(url_for("blood_requests"))

        except ValueError:
            flash("Please enter valid request details.", "error")
        except IntegrityError:
            connection.rollback()
            flash("Unable to add the blood request. Please check the details.", "error")

    cursor.close()
    connection.close()

    return render_template(
        "requests.html",
        requests=[],
        hospitals=hospital_list,
        blood_groups=blood_groups,
        show_form=True,
        search="",
        selected_status="",
        selected_urgency="",
        admin_name=session.get("admin_name")
    )


# ==========================================
# EDIT AND RESUBMIT BLOOD REQUEST
# ==========================================

@app.route("/edit-request/<int:request_id>", methods=["GET", "POST"])
def edit_blood_request(request_id):
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT
            request_id,
            hospital_id,
            blood_group_id,
            units_requested,
            urgency,
            request_status,
            request_date
        FROM blood_requests
        WHERE request_id = %s
    """, (request_id,))

    blood_request = cursor.fetchone()

    if not blood_request:
        cursor.close()
        connection.close()
        flash("Blood request not found.", "error")
        return redirect(url_for("blood_requests"))

    editable_statuses = ["Pending", "Rejected", "Cancelled"]

    if blood_request["request_status"] not in editable_statuses:
        cursor.close()
        connection.close()
        flash(
            "Only Pending, Rejected, or Cancelled requests can be edited.",
            "error"
        )
        return redirect(url_for("blood_requests"))

    cursor.execute("""
        SELECT hospital_id, hospital_name
        FROM hospitals
        ORDER BY hospital_name
    """)
    hospital_list = cursor.fetchall()

    cursor.execute("""
        SELECT blood_group_id, group_code
        FROM blood_groups
        ORDER BY blood_group_id
    """)
    blood_groups = cursor.fetchall()

    if request.method == "POST":
        try:
            hospital_id = int(
                request.form.get("hospital_id", "").strip()
            )
            blood_group_id = int(
                request.form.get("blood_group_id", "").strip()
            )
            units_requested = int(
                request.form.get("units_requested", "").strip()
            )
            urgency = request.form.get("urgency", "").strip()

            if units_requested <= 0:
                flash("Units requested must be greater than zero.", "error")
            elif urgency not in ["Normal", "Urgent", "Emergency"]:
                flash("Please select a valid urgency.", "error")
            else:
                cursor.execute("""
                    SELECT hospital_id
                    FROM hospitals
                    WHERE hospital_id = %s
                """, (hospital_id,))
                hospital = cursor.fetchone()

                cursor.execute("""
                    SELECT blood_group_id
                    FROM blood_groups
                    WHERE blood_group_id = %s
                """, (blood_group_id,))
                group = cursor.fetchone()

                if not hospital:
                    flash("Please select a valid hospital.", "error")
                elif not group:
                    flash("Please select a valid blood group.", "error")
                else:
                    cursor.execute("""
                        SELECT request_status
                        FROM blood_requests
                        WHERE request_id = %s
                        FOR UPDATE
                    """, (request_id,))
                    current_request = cursor.fetchone()

                    if not current_request:
                        flash("Blood request not found.", "error")
                    elif current_request["request_status"] not in editable_statuses:
                        flash(
                            "This request can no longer be edited.",
                            "error"
                        )
                    else:
                        new_status = "Pending"

                        if current_request["request_status"] in [
                            "Rejected", "Cancelled"
                        ]:
                            cursor.execute("""
                                UPDATE blood_requests
                                SET hospital_id = %s,
                                    blood_group_id = %s,
                                    units_requested = %s,
                                    urgency = %s,
                                    request_status = %s,
                                    request_date = CURRENT_TIMESTAMP
                                WHERE request_id = %s
                            """, (
                                hospital_id,
                                blood_group_id,
                                units_requested,
                                urgency,
                                new_status,
                                request_id
                            ))
                        else:
                            cursor.execute("""
                                UPDATE blood_requests
                                SET hospital_id = %s,
                                    blood_group_id = %s,
                                    units_requested = %s,
                                    urgency = %s
                                WHERE request_id = %s
                            """, (
                                hospital_id,
                                blood_group_id,
                                units_requested,
                                urgency,
                                request_id
                            ))

                        connection.commit()
                        cursor.close()
                        connection.close()

                        flash(
                            "Blood request updated and submitted successfully!",
                            "success"
                        )
                        return redirect(url_for("blood_requests"))

        except ValueError:
            flash("Please enter valid request details.", "error")
        except IntegrityError:
            connection.rollback()
            flash(
                "Unable to update the blood request. Please check the details.",
                "error"
            )

    cursor.close()
    connection.close()

    return render_template(
        "edit_request.html",
        blood_request=blood_request,
        hospitals=hospital_list,
        blood_groups=blood_groups,
        admin_name=session.get("admin_name")
    )


# ==========================================
# UPDATE BLOOD REQUEST STATUS
# ==========================================

@app.route("/update-request/<int:request_id>", methods=["POST"])
def update_blood_request(request_id):
    if not admin_required():
        return redirect(url_for("login"))

    new_status = request.form.get("request_status", "")

    # All six statuses shown in the dropdown are accepted.
    allowed_statuses = [
        "Pending",
        "Approved",
        "Partially Fulfilled",
        "Fulfilled",
        "Rejected",
        "Cancelled"
    ]

    if new_status not in allowed_statuses:
        flash("Invalid request status.", "error")
        return redirect(url_for("blood_requests"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT request_id, request_status
        FROM blood_requests
        WHERE request_id = %s
        FOR UPDATE
    """, (request_id,))

    blood_request = cursor.fetchone()

    if not blood_request:
        cursor.close()
        connection.close()
        flash("Blood request not found.", "error")
        return redirect(url_for("blood_requests"))

    # Once a request has entered distribution, do not change it here.
    if blood_request["request_status"] in [
        "Fulfilled", "Partially Fulfilled"
    ]:
        cursor.close()
        connection.close()
        flash(
            "This request has already entered distribution and cannot be changed here.",
            "error"
        )
        return redirect(url_for("blood_requests"))

    cursor.execute("""
        UPDATE blood_requests
        SET request_status = %s
        WHERE request_id = %s
    """, (new_status, request_id))

    connection.commit()
    cursor.close()
    connection.close()

    flash("Blood request status updated successfully!", "success")
    return redirect(url_for("blood_requests"))


# ==========================================

# ==========================================
# DISTRIBUTION MANAGEMENT
# ==========================================

@app.route("/distributions")
def distributions():
    if not admin_required():
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT
            br.request_id,
            h.hospital_name,
            bg.group_code,
            br.units_requested,
            br.units_requested - COUNT(ds.distribution_id) AS remaining_units
        FROM blood_requests br
        INNER JOIN hospitals h ON br.hospital_id = h.hospital_id
        INNER JOIN blood_groups bg ON br.blood_group_id = bg.blood_group_id
        LEFT JOIN distributions ds ON br.request_id = ds.request_id
        WHERE br.request_status IN ('Approved', 'Partially Fulfilled')
        GROUP BY br.request_id, h.hospital_name, bg.group_code,
                 br.units_requested
        HAVING remaining_units > 0
        ORDER BY br.request_date ASC
    """)
    eligible_requests = cursor.fetchall()

    cursor.execute("""
        SELECT
            bi.unit_id,
            bi.unit_code,
            bg.group_code
        FROM blood_inventory bi
        INNER JOIN donations dn ON bi.donation_id = dn.donation_id
        INNER JOIN blood_groups bg ON dn.blood_group_id = bg.blood_group_id
        WHERE bi.unit_status = 'Available'
          AND bi.screening_status = 'Passed'
          AND bi.expires_at >= CURDATE()
        ORDER BY bi.unit_id
    """)
    available_units = cursor.fetchall()

    cursor.execute("""
        SELECT
            ds.distribution_id,
            ds.request_id,
            h.hospital_name,
            bg.group_code,
            bi.unit_code,
            a.full_name AS admin_name,
            ds.distributed_at
        FROM distributions ds
        INNER JOIN blood_requests br ON ds.request_id = br.request_id
        INNER JOIN hospitals h ON br.hospital_id = h.hospital_id
        INNER JOIN blood_groups bg ON br.blood_group_id = bg.blood_group_id
        INNER JOIN blood_inventory bi ON ds.unit_id = bi.unit_id
        INNER JOIN admins a ON ds.admin_id = a.admin_id
        ORDER BY ds.distribution_id DESC
    """)
    distribution_list = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "distributions.html",
        eligible_requests=eligible_requests,
        available_units=available_units,
        distributions=distribution_list,
        admin_name=session.get("admin_name")
    )


@app.route("/add-distribution", methods=["POST"])
def add_distribution():
    if not admin_required():
        return redirect(url_for("login"))

    try:
        request_id = int(request.form.get("request_id", ""))
        unit_id = int(request.form.get("unit_id", ""))
    except (ValueError, TypeError):
        flash("Please select a valid request and blood unit.", "error")
        return redirect(url_for("distributions"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        connection.start_transaction()

        cursor.execute("""
            SELECT request_id, blood_group_id, units_requested, request_status
            FROM blood_requests
            WHERE request_id = %s
            FOR UPDATE
        """, (request_id,))
        blood_request = cursor.fetchone()

        if not blood_request or blood_request["request_status"] not in [
            "Approved", "Partially Fulfilled"
        ]:
            raise ValueError("This request is not eligible for distribution.")

        cursor.execute("""
            SELECT unit_id, unit_status, screening_status, expires_at,
                   dn.blood_group_id
            FROM blood_inventory bi
            INNER JOIN donations dn ON bi.donation_id = dn.donation_id
            WHERE bi.unit_id = %s
            FOR UPDATE
        """, (unit_id,))
        unit = cursor.fetchone()

        if not unit:
            raise ValueError("Blood unit not found.")

        if (
            unit["unit_status"] != "Available"
            or unit["screening_status"] != "Passed"
            or unit["expires_at"] < date.today()
        ):
            raise ValueError("This blood unit is not available for distribution.")

        if unit["blood_group_id"] != blood_request["blood_group_id"]:
            raise ValueError("Blood group does not match the request.")

        cursor.execute("""
            SELECT COUNT(*) AS issued
            FROM distributions
            WHERE request_id = %s
        """, (request_id,))
        issued = cursor.fetchone()["issued"]

        if issued >= blood_request["units_requested"]:
            raise ValueError("All requested units have already been distributed.")

        cursor.execute("""
            INSERT INTO distributions (request_id, unit_id, admin_id)
            VALUES (%s, %s, %s)
        """, (request_id, unit_id, session["admin_id"]))

        cursor.execute("""
            UPDATE blood_inventory
            SET unit_status = 'Issued'
            WHERE unit_id = %s
        """, (unit_id,))

        new_status = (
            "Fulfilled"
            if issued + 1 == blood_request["units_requested"]
            else "Partially Fulfilled"
        )

        cursor.execute("""
            UPDATE blood_requests
            SET request_status = %s
            WHERE request_id = %s
        """, (new_status, request_id))

        connection.commit()
        flash("Blood unit distributed successfully!", "success")

    except ValueError as error:
        connection.rollback()
        flash(str(error), "error")

    except IntegrityError:
        connection.rollback()
        flash("This blood unit has already been distributed.", "error")

    except Exception:
        connection.rollback()
        flash("Distribution failed. Please try again.", "error")

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("distributions"))

# LOGOUT
# ==========================================

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ==========================================
# DATABASE CONNECTION TEST
# ==========================================

@app.route("/test-db")
def test_db():
    connection = get_db_connection()
    cursor = connection.cursor()
    cursor.execute("SELECT 'Database connected successfully!'")
    result = cursor.fetchone()
    cursor.close()
    connection.close()
    return result[0]


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
