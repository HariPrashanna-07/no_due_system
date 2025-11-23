from flask import Flask, render_template, request, redirect, session, url_for, flash, send_file, g
from werkzeug.security import generate_password_hash, check_password_hash
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
import pymysql
import os
from db_config import get_db_connection


# ---------------- APP CONFIG ----------------
app = Flask(__name__)
app.secret_key = 'no_due_secret'

# Database configuration
app.config['MYSQL_HOST'] = 'localhost'
app.config['MYSQL_USER'] = 'root'
app.config['MYSQL_PASSWORD'] = '1234'  # ✅ your confirmed working password
app.config['MYSQL_DB'] = 'no_due_system'

# Create upload directory
os.makedirs("static/uploads", exist_ok=True)

# ---------- DATABASE CONNECTION HELPERS ----------
def get_db_connection():
    return pymysql.connect(
        host=app.config['MYSQL_HOST'],
        user=app.config['MYSQL_USER'],
        password=app.config['MYSQL_PASSWORD'],
        database=app.config['MYSQL_DB'],
        cursorclass=pymysql.cursors.DictCursor
    )

@app.before_request
def before_request():
    """Create DB connection before each request"""
    g.db = get_db_connection()
    g.cursor = g.db.cursor()

@app.teardown_request
def teardown_request(exception):
    """Close DB connection after each request"""
    if hasattr(g, 'cursor'):
        g.cursor.close()
    if hasattr(g, 'db'):
        g.db.close()


# ---------------- LOGIN ----------------
@app.route('/', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        uname = request.form['username']
        pwd = request.form['password']

        try:
            g.cursor.execute("SELECT user_id, role, password_hash FROM users WHERE username=%s", (uname,))
            user = g.cursor.fetchone()
        except Exception as e:
            flash("⚠️ Database connection failed!", "danger")
            print("DB Error:", e)
            return render_template('login.html')

        if user and check_password_hash(user['password_hash'], pwd):
            session['user_id'] = user['user_id']
            session['role'] = user['role']
            flash("Login successful!", "success")
            return redirect('/dashboard')
        else:
            flash("Invalid username or password", "danger")

    return render_template('login.html')


# ---------------- DASHBOARD ROUTER ----------------
@app.route('/dashboard')
def dashboard():
    if 'role' not in session:
        return redirect('/')
    if session['role'] == 'student':
        return redirect('/student')
    elif session['role'] == 'teacher':
        return redirect('/teacher')
    else:
        return redirect('/admin')


# ---------------- STUDENT DASHBOARD ----------------
@app.route('/student')
def student_dashboard():
    if 'user_id' not in session or session['role'] != 'student':
        return redirect('/')

    sid = session['user_id']
    g.cursor.execute("""
        SELECT a.assignment_id, a.title, a.description, a.due_date, s.file_path
        FROM assignments a
        LEFT JOIN submissions s ON a.assignment_id = s.assignment_id AND s.student_id = %s
    """, (sid,))
    assignments = g.cursor.fetchall()

    # No due clearance status
    g.cursor.execute("SELECT COUNT(*) AS cleared FROM no_due_status WHERE student_id=%s AND is_cleared=1", (sid,))
    cleared = g.cursor.fetchone()['cleared']
    g.cursor.execute("SELECT COUNT(*) AS total FROM student_subjects WHERE student_id=%s", (sid,))
    total = g.cursor.fetchone()['total']
    all_cleared = (cleared == total and total > 0)

    # Check hall ticket
    g.cursor.execute("SELECT pdf_path FROM hall_ticket WHERE student_id=%s", (sid,))
    ticket = g.cursor.fetchone()
    hall_ticket_path = ticket['pdf_path'] if ticket else None

    return render_template('student_dashboard.html',
                           assignments=assignments,
                           all_cleared=all_cleared,
                           hall_ticket_path=hall_ticket_path)


# ---------------- STUDENT UPLOAD ----------------
@app.route('/upload/<int:assignment_id>', methods=['POST'])
def upload_assignment(assignment_id):
    if 'user_id' not in session or session['role'] != 'student':
        return redirect('/')

    file = request.files['file']
    sid = session['user_id']

    if file:
        filename = f"{sid}_{assignment_id}_{file.filename}"
        filepath = os.path.join('static', 'uploads', filename)
        file.save(filepath)

        g.cursor.execute("""
            INSERT INTO submissions (assignment_id, student_id, file_path, submitted_at)
            VALUES (%s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE file_path=%s, submitted_at=NOW()
        """, (assignment_id, sid, filepath, filepath))
        g.db.commit()
        flash("Assignment uploaded successfully!", "success")

    return redirect('/student')
@app.route('/teacher')
def teacher_dashboard():
    if 'user_id' not in session or session['role'] != 'teacher':
        return redirect('/')

    tid = session['user_id']

    # ✅ Get all class_ids assigned to this teacher
    g.cursor.execute("SELECT class_id FROM class_teachers WHERE teacher_id = %s", (tid,))
    class_ids = [row['class_id'] for row in g.cursor.fetchall()]

    if not class_ids:
        flash("⚠️ No classes assigned to you yet.", "warning")
        return render_template('teacher_dashboard.html', data=[])

    class_ids_str = ','.join(map(str, class_ids))

    # ✅ Fetch all students from those classes with their assignment progress
    query = f"""
        SELECT 
            s.user_id AS student_id,
            s.name AS student_name,
            c.class_name AS class_name,
            COUNT(DISTINCT sub.assignment_id) AS submitted,
            (
                SELECT COUNT(*) 
                FROM assignments a 
                WHERE a.class_id = c.class_id
            ) AS total
        FROM users s
        JOIN class_members cm ON s.user_id = cm.user_id
        JOIN classes c ON cm.class_id = c.class_id
        LEFT JOIN submissions sub ON sub.student_id = s.user_id
        WHERE cm.class_id IN ({class_ids_str})
        GROUP BY s.user_id, c.class_id
        ORDER BY c.class_name, s.name;
    """

    g.cursor.execute(query)
    data = g.cursor.fetchall()

    return render_template('teacher_dashboard.html', data=data)

# ---------------- TEACHER GIVE NO DUE ----------------
# ---------------- TEACHER GIVE NO DUE ----------------
@app.route('/give_nodue/<int:student_id>/<int:subject_id>')
def give_no_due(student_id, subject_id):
    if 'user_id' not in session or session['role'] != 'teacher':
        return redirect('/')

    tid = session['user_id']
    g.cursor.execute("""
        INSERT INTO no_due_status (student_id, subject_id, teacher_id, is_cleared, cleared_on)
        VALUES (%s, %s, %s, TRUE, NOW())
        ON DUPLICATE KEY UPDATE is_cleared=TRUE, cleared_on=NOW()
    """, (student_id, subject_id, tid))
    g.db.commit()
    flash("✅ No Due granted successfully!", "success")
    return redirect('/teacher')

# ---------------- ADMIN DASHBOARD ----------------
@app.route('/admin')
def admin_dashboard():
    if 'role' not in session or session['role'] != 'admin':
        return redirect('/')

    # Students
    g.cursor.execute("""
        SELECT u.user_id, u.name, u.department,
        (SELECT COUNT(*) FROM no_due_status WHERE student_id=u.user_id AND is_cleared=1) AS cleared,
        (SELECT COUNT(*) FROM student_subjects WHERE student_id=u.user_id) AS total
        FROM users u WHERE u.role='student'
    """)
    students = g.cursor.fetchall()

    # Teachers
    g.cursor.execute("SELECT user_id, username, name, department FROM users WHERE role='teacher'")
    teachers = g.cursor.fetchall()

    # Classes
    g.cursor.execute("SELECT * FROM classes")
    classes = g.cursor.fetchall()

    return render_template('admin_dashboard.html', students=students, teachers=teachers, classes=classes)
@app.route('/admin/class/<int:class_id>')
def view_class(class_id):
    if 'role' not in session or session['role'] != 'admin':
        return redirect('/')

    # Fetch class info
    g.cursor.execute("SELECT * FROM classes WHERE class_id=%s", (class_id,))
    class_info = g.cursor.fetchone()

    # Fetch assigned teachers
    g.cursor.execute("""
        SELECT u.name, u.department
        FROM class_teachers ct
        JOIN users u ON ct.teacher_id = u.user_id
        WHERE ct.class_id=%s
    """, (class_id,))
    teachers = g.cursor.fetchall()

    # Fetch students in the class with their clearance progress
    g.cursor.execute("""
        SELECT u.user_id, u.name, u.department,
               (SELECT COUNT(*) FROM no_due_status WHERE student_id=u.user_id AND is_cleared=1) AS cleared,
               (SELECT COUNT(*) FROM student_subjects WHERE student_id=u.user_id) AS total
        FROM class_members cm
        JOIN users u ON cm.user_id = u.user_id
        WHERE cm.class_id=%s AND cm.role='student'
    """, (class_id,))
    students = g.cursor.fetchall()

    return render_template('admin_view_class.html',
                           class_info=class_info,
                           teachers=teachers,
                           students=students)

@app.route('/admin/assign_teacher', methods=['GET', 'POST'])
def assign_teacher():
    if 'role' not in session or session['role'] != 'admin':
        return redirect('/')

    # Fetch classes and teachers for dropdowns
    g.cursor.execute("SELECT * FROM classes")
    classes = g.cursor.fetchall()
    g.cursor.execute("SELECT user_id, name FROM users WHERE role='teacher'")
    teachers = g.cursor.fetchall()

    if request.method == 'POST':
        class_id = request.form['class_id']
        teacher_id = request.form['teacher_id']

        g.cursor.execute("""
            INSERT INTO class_teachers (class_id, teacher_id)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE teacher_id = VALUES(teacher_id)
        """, (class_id, teacher_id))
        g.db.commit()
        flash("✅ Teacher assigned successfully!", "success")

    # Fetch existing assignments
    g.cursor.execute("""
        SELECT ct.id, c.class_name, u.name AS teacher_name
        FROM class_teachers ct
        JOIN classes c ON ct.class_id = c.class_id
        JOIN users u ON ct.teacher_id = u.user_id
    """)
    assignments = g.cursor.fetchall()

    return render_template('admin_assign_teacher.html', classes=classes, teachers=teachers, assignments=assignments)

@app.route('/admin/classes', methods=['GET', 'POST'])
def manage_classes():
    if 'role' not in session or session['role'] != 'admin':
        return redirect('/')

    if request.method == 'POST':
        cname = request.form['class_name']
        dept = request.form['department']
        year = request.form['year']

        g.cursor.execute("INSERT INTO classes (class_name, department, year) VALUES (%s, %s, %s)",
                         (cname, dept, year))
        g.db.commit()
        flash("✅ Class added successfully!", "success")

    g.cursor.execute("SELECT * FROM classes")
    classes = g.cursor.fetchall()
    return render_template('admin_classes.html', classes=classes)
@app.route('/admin/add_teacher', methods=['GET', 'POST'])
def add_teacher():
    if 'role' not in session or session['role'] != 'admin':
        return redirect('/')

    if request.method == 'POST':
        uname = request.form['username']
        name = request.form['name']
        dept = request.form['department']
        pwd = request.form['password']
        hashed = generate_password_hash(pwd)

        g.cursor.execute("INSERT INTO users (username, name, role, department, password_hash) VALUES (%s, %s, 'teacher', %s, %s)",
                         (uname, name, dept, hashed))
        g.db.commit()
        flash("✅ Teacher added successfully!", "success")

    return render_template('admin_add_teacher.html')
@app.route('/admin/add_student', methods=['GET', 'POST'])
def add_student():
    if 'role' not in session or session['role'] != 'admin':
        return redirect('/')

    g.cursor.execute("SELECT * FROM classes")
    classes = g.cursor.fetchall()

    if request.method == 'POST':
        uname = request.form['username']
        name = request.form['name']
        dept = request.form['department']
        pwd = request.form['password']
        class_id = request.form['class_id']
        hashed = generate_password_hash(pwd)

        # Create user
        g.cursor.execute("INSERT INTO users (username, name, role, department, password_hash) VALUES (%s, %s, 'student', %s, %s)",
                         (uname, name, dept, hashed))
        student_id = g.cursor.lastrowid

        # Add to class
        g.cursor.execute("INSERT INTO class_members (class_id, user_id, role) VALUES (%s, %s, 'student')",
                         (class_id, student_id))
        g.db.commit()
        flash("✅ Student added successfully!", "success")

    return render_template('admin_add_student.html', classes=classes)

# ---------------- ADMIN GENERATE HALL TICKET ----------------
@app.route('/generate_hall_ticket/<int:student_id>')
def generate_hall_ticket(student_id):
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect('/')

    g.cursor.execute("SELECT COUNT(*) AS cleared FROM no_due_status WHERE student_id=%s AND is_cleared=1", (student_id,))
    cleared = g.cursor.fetchone()['cleared']
    g.cursor.execute("SELECT COUNT(*) AS total FROM student_subjects WHERE student_id=%s", (student_id,))
    total = g.cursor.fetchone()['total']

    if cleared == total and total > 0:
        pdf_path = f"static/uploads/hall_ticket_{student_id}.pdf"
        c = canvas.Canvas(pdf_path, pagesize=A4)
        width, height = A4
        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(width / 2, height - 80, "COLLEGE OF ENGINEERING - HALL TICKET")
        c.setFont("Helvetica", 12)
        c.drawString(100, height - 130, f"Student ID: {student_id}")
        c.drawString(100, height - 150, f"Subjects Cleared: {cleared}/{total}")
        c.drawString(100, height - 180, "Status: ✅ All No Dues Cleared")
        c.drawString(100, height - 230, "Principal Signature: __________________________")
        c.save()

        g.cursor.execute("""
            INSERT INTO hall_ticket (student_id, generated_on, pdf_path)
            VALUES (%s, NOW(), %s)
            ON DUPLICATE KEY UPDATE generated_on=NOW(), pdf_path=%s
        """, (student_id, pdf_path, pdf_path))
        g.db.commit()
        flash("🎫 Hall Ticket Generated!", "success")
    else:
        flash("Cannot generate hall ticket — pending no dues.", "warning")

    return redirect('/admin')


# ---------------- STUDENT DOWNLOAD HALL TICKET ----------------
@app.route('/download_hall_ticket')
def download_hall_ticket():
    if 'user_id' not in session or session['role'] != 'student':
        return redirect('/')

    sid = session['user_id']
    g.cursor.execute("SELECT COUNT(*) AS cleared FROM no_due_status WHERE student_id=%s AND is_cleared=1", (sid,))
    cleared = g.cursor.fetchone()['cleared']
    g.cursor.execute("SELECT COUNT(*) AS total FROM student_subjects WHERE student_id=%s", (sid,))
    total = g.cursor.fetchone()['total']

    if cleared != total or total == 0:
        flash("Hall Ticket unavailable until all No Dues are cleared.", "warning")
        return redirect('/student')

    g.cursor.execute("SELECT name, department FROM users WHERE user_id=%s", (sid,))
    student = g.cursor.fetchone()
    pdf_path = f"static/uploads/hall_ticket_{sid}.pdf"
    c = canvas.Canvas(pdf_path, pagesize=A4)
    width, height = A4
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(width / 2, height - 80, "COLLEGE OF ENGINEERING - HALL TICKET")
    c.setFont("Helvetica", 12)
    c.drawString(100, height - 130, f"Name: {student['name']}")
    c.drawString(100, height - 150, f"Department: {student['department']}")
    c.drawString(100, height - 170, f"Student ID: {sid}")
    c.drawString(100, height - 190, f"Subjects Cleared: {cleared}/{total}")
    c.drawString(100, height - 210, "Status: ✅ All No Dues Cleared")
    c.save()

    g.cursor.execute("""
        INSERT INTO hall_ticket (student_id, generated_on, pdf_path)
        VALUES (%s, NOW(), %s)
        ON DUPLICATE KEY UPDATE generated_on=NOW(), pdf_path=%s
    """, (sid, pdf_path, pdf_path))
    g.db.commit()

    return send_file(pdf_path, as_attachment=True)


# ---------------- LOGOUT ----------------
@app.route('/logout')
def logout():
    session.clear()
    flash("Logged out successfully.", "info")
    return redirect('/')


# ---------------- MAIN ----------------
if __name__ == '__main__':
    try:
        conn = get_db_connection()
        print("✅ Flask connected to database successfully!")
        conn.close()
    except Exception as e:
        print("❌ Flask DB connection error:", e)

    app.run(debug=True)
