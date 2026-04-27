# Load .env file if it exists (for local development)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv not installed — use system env vars

from flask import (Flask, render_template, request, redirect,
                   url_for, session, jsonify, send_from_directory, abort)
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime
from functools import wraps
import os, uuid

app = Flask(__name__)

# ─── Config ───────────────────────────────────────────────────────────────────
app.secret_key = os.environ.get('SECRET_KEY', 'smartshare_secret_2026')

# ── Database configuration ────────────────────────────────────────────────────
# On Render: DATABASE_URL env var points to /var/data/smartshare.db (persistent disk)
# Locally:   falls back to smartshare.db in the project folder
_db_url = os.environ.get('DATABASE_URL', '')

if not _db_url:
    # Local development — store next to app.py
    BASE_DIR = os.path.abspath(os.path.dirname(__file__))
    _db_url = 'sqlite:///' + os.path.join(BASE_DIR, 'smartshare.db')
elif _db_url.startswith('postgres://'):
    # Render sometimes uses the old postgres:// prefix — SQLAlchemy needs postgresql://
    _db_url = _db_url.replace('postgres://', 'postgresql://', 1)

app.config['SQLALCHEMY_DATABASE_URI'] = _db_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_pre_ping': True,   # test connection before use — prevents stale connection errors
}

# ── Upload folder ─────────────────────────────────────────────────────────────
# On Render: /var/data/uploads lives on the persistent disk
# Locally:   ./uploads inside the project folder
app.config['UPLOAD_FOLDER'] = os.environ.get(
    'UPLOAD_FOLDER',
    os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')
)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB

ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx', 'txt', 'jpg', 'png'}

db = SQLAlchemy(app)

# ─── Models ───────────────────────────────────────────────────────────────────

class User(db.Model):
    __tablename__ = 'users'
    id               = db.Column(db.Integer, primary_key=True)
    name             = db.Column(db.String(120), nullable=False)
    email            = db.Column(db.String(120), unique=True, nullable=False)
    password_hash    = db.Column(db.String(256), nullable=False)
    role             = db.Column(db.String(20),  nullable=False)   # student / teacher / admin
    assigned_subject = db.Column(db.String(50),  nullable=True)    # teachers only
    bio              = db.Column(db.String(300),  nullable=True)
    avatar_color     = db.Column(db.String(7),   nullable=True, default='#3b82f6')
    created_at       = db.Column(db.DateTime, default=datetime.utcnow)

    notes = db.relationship('Note', backref='uploader', lazy=True,
                            foreign_keys='Note.uploaded_by_id')

    def set_password(self, pw):   self.password_hash = generate_password_hash(pw)
    def check_password(self, pw): return check_password_hash(self.password_hash, pw)

    def to_session(self):
        return {'id': self.id, 'name': self.name, 'email': self.email,
                'role': self.role, 'subject': self.assigned_subject}


class Note(db.Model):
    __tablename__ = 'notes'
    id                = db.Column(db.Integer, primary_key=True)
    title             = db.Column(db.String(200), nullable=False)
    description       = db.Column(db.Text,        nullable=True)
    subject           = db.Column(db.String(50),  nullable=False)   # "DSA"
    subject_key       = db.Column(db.String(50),  nullable=False)   # "dsa"
    filename          = db.Column(db.String(300),  nullable=True)   # uuid-stored name
    original_filename = db.Column(db.String(300),  nullable=True)   # original upload name
    uploaded_by_id    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    uploaded_at       = db.Column(db.DateTime, default=datetime.utcnow)

    def formatted_date(self):   return self.uploaded_at.strftime('%b %d, %Y')
    def display_filename(self): return self.original_filename or self.filename or 'file'
    def file_extension(self):
        n = self.original_filename or self.filename or ''
        return n.rsplit('.', 1)[-1].lower() if '.' in n else ''
    def file_icon(self):
        return {'pdf':'fas fa-file-pdf','doc':'fas fa-file-word','docx':'fas fa-file-word',
                'txt':'fas fa-file-alt','jpg':'fas fa-file-image',
                'jpeg':'fas fa-file-image','png':'fas fa-file-image'
               }.get(self.file_extension(), 'fas fa-file')


# ─── Constants ────────────────────────────────────────────────────────────────

SUBJECT_META = {
    "dsa":              {"title":"DSA Notes",              "subtitle":"Data Structures and Algorithms","icon":"fas fa-code",          "label":"DSA"},
    "dbms":             {"title":"DBMS Notes",             "subtitle":"Database Management Systems",  "icon":"fas fa-database",      "label":"DBMS"},
    "python":           {"title":"Python Notes",           "subtitle":"Python Programming",           "icon":"fab fa-python",        "label":"Python"},
    "maths":            {"title":"Maths Notes",            "subtitle":"Mathematics",                  "icon":"fas fa-calculator",    "label":"Maths"},
    "stockmarket":      {"title":"Stock Market Notes",     "subtitle":"Stock Market & Finance",       "icon":"fas fa-chart-line",    "label":"Stock Market"},
    "computer_network": {"title":"Computer Network Notes", "subtitle":"Computer Networks",            "icon":"fas fa-network-wired", "label":"Computer Network"},
}

SUBJECT_ROUTES = {
    "DSA":"dsa","DBMS":"dbms","Python":"python",
    "Maths":"maths","Stock Market":"stockmarket","Computer Network":"computer_network",
}

# ─── Helpers ──────────────────────────────────────────────────────────────────

def allowed_file(fn):
    return '.' in fn and fn.rsplit('.',1)[1].lower() in ALLOWED_EXTENSIONS

def login_required(f):
    @wraps(f)
    def d(*a,**kw):
        if not session.get('user'): return redirect(url_for('login'))
        return f(*a,**kw)
    return d

def admin_required(f):
    @wraps(f)
    def d(*a,**kw):
        u = session.get('user')
        if not u or u['role'] != 'admin': return redirect(url_for('login'))
        return f(*a,**kw)
    return d

# ─── Auth ─────────────────────────────────────────────────────────────────────

@app.route('/', methods=['GET','POST'])
@app.route('/login', methods=['GET','POST'])
def login():
    if session.get('user'):
        u = session['user']
        return redirect(url_for('admin_dashboard') if u['role']=='admin' else url_for('home'))
    error = None
    if request.method == 'POST':
        email = request.form.get('email','').strip()
        pw    = request.form.get('password','').strip()
        if not email or not pw:
            error = "All fields are required."
        else:
            user = User.query.filter_by(email=email).first()
            if not user or not user.check_password(pw):
                error = "Invalid email or password."
            else:
                session['user'] = user.to_session()
                return redirect(url_for('admin_dashboard') if user.role=='admin' else url_for('home'))
    return render_template('login.html', error=error)


@app.route('/register', methods=['GET','POST'])
def register():
    """Students self-register only — role is always 'student'."""
    error = None
    if request.method == 'POST':
        name  = request.form.get('name','').strip()
        email = request.form.get('email','').strip()
        pw    = request.form.get('password','').strip()
        if not all([name, email, pw]):
            error = "All fields are required."
        elif len(pw) < 6:
            error = "Password must be at least 6 characters."
        elif User.query.filter_by(email=email).first():
            error = "Email already registered."
        else:
            u = User(name=name, email=email, role='student')
            u.set_password(pw)
            db.session.add(u)
            db.session.commit()
            session['user'] = u.to_session()
            return redirect(url_for('home'))
    return render_template('register.html', error=error)


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ─── Home ─────────────────────────────────────────────────────────────────────

@app.route('/home')
@login_required
def home():
    u = session['user']
    # Teacher: only their subject. Student/Admin: all.
    if u['role'] == 'teacher':
        subjects = [(u['subject'], SUBJECT_META.get(SUBJECT_ROUTES.get(u['subject'],'')), SUBJECT_ROUTES.get(u['subject'],''))]
    else:
        subjects = [(v['label'], v, k) for k, v in SUBJECT_META.items()]
    return render_template('home.html', user=u, subjects=subjects)

# ─── Upload ───────────────────────────────────────────────────────────────────

@app.route('/upload', methods=['GET','POST'])
@login_required
def upload():
    u = session['user']
    if u['role'] not in ('teacher','admin'):
        return redirect(url_for('home'))

    # Teacher can only upload to their assigned subject
    allowed_subjects = [u['subject']] if u['role']=='teacher' else list(SUBJECT_ROUTES.keys())
    message = None

    if request.method == 'POST':
        subject     = request.form.get('subject','').strip()
        title       = request.form.get('title','').strip()
        description = request.form.get('description','').strip()
        file        = request.files.get('file')

        if not subject or not title or not file or file.filename == '':
            message = ('error','Please fill in all required fields.')
        elif u['role']=='teacher' and subject != u['subject']:
            message = ('error','You can only upload to your assigned subject.')
        elif not allowed_file(file.filename):
            message = ('error','File type not allowed.')
        else:
            orig  = secure_filename(file.filename)
            ext   = orig.rsplit('.',1)[-1].lower() if '.' in orig else ''
            saved = f"{uuid.uuid4().hex}.{ext}" if ext else uuid.uuid4().hex
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], saved))
            s_key = SUBJECT_ROUTES.get(subject, subject.lower().replace(' ','_'))
            note = Note(title=title, description=description, subject=subject,
                        subject_key=s_key, filename=saved, original_filename=orig,
                        uploaded_by_id=u['id'])
            db.session.add(note)
            db.session.commit()
            message = ('success','Note uploaded successfully!')

    return render_template('upload.html', user=u, message=message,
                           allowed_subjects=allowed_subjects)

# ─── Notes ────────────────────────────────────────────────────────────────────

@app.route('/my_notes')
@login_required
def my_notes():
    u = session['user']
    return render_template('my_notes.html', user=u,
                           is_teacher=(u['role']=='teacher'))


@app.route('/notes/<subject_key>')
@login_required
def subject_notes(subject_key):
    u    = session['user']
    meta = SUBJECT_META.get(subject_key)
    if not meta: return redirect(url_for('my_notes'))

    # Teacher can only see their own subject
    if u['role'] == 'teacher':
        teacher_key = SUBJECT_ROUTES.get(u['subject'],'')
        if subject_key != teacher_key:
            return redirect(url_for('home'))

    notes = Note.query.filter_by(subject_key=subject_key)\
                      .order_by(Note.uploaded_at.desc()).all()
    can_manage = u['role'] in ('teacher','admin')
    return render_template('subject_notes.html', user=u, data=meta,
                           notes=notes, subject_key=subject_key,
                           is_authorized=can_manage)


@app.route('/notes/<subject_key>/delete/<int:note_id>', methods=['POST'])
@login_required
def delete_note(subject_key, note_id):
    u = session['user']
    if u['role'] not in ('teacher','admin'):
        return jsonify({'error':'Unauthorized'}), 403
    note = Note.query.get_or_404(note_id)
    # Teacher can only delete from their subject
    if u['role']=='teacher' and note.subject_key != SUBJECT_ROUTES.get(u['subject'],''):
        return jsonify({'error':'Unauthorized'}), 403
    if note.filename:
        fp = os.path.join(app.config['UPLOAD_FOLDER'], note.filename)
        if os.path.exists(fp): os.remove(fp)
    db.session.delete(note)
    db.session.commit()
    return jsonify({'success': True})


@app.route('/notes/download/<int:note_id>')
@login_required
def download_note(note_id):
    note = Note.query.get_or_404(note_id)
    if not note.filename: abort(404)
    upload_dir = os.path.abspath(app.config['UPLOAD_FOLDER'])
    if not os.path.exists(os.path.join(upload_dir, note.filename)): abort(404)
    return send_from_directory(upload_dir, note.filename,
                               as_attachment=True,
                               download_name=note.original_filename or note.filename)

# ─── Admin ────────────────────────────────────────────────────────────────────

@app.route('/admin')
@admin_required
def admin_dashboard():
    u         = session['user']
    teachers  = User.query.filter_by(role='teacher').order_by(User.name).all()
    students  = User.query.filter_by(role='student').order_by(User.created_at.desc()).all()
    rec_notes = Note.query.order_by(Note.uploaded_at.desc()).limit(10).all()
    stats = {
        'total_users': User.query.count() - 1,   # exclude admin from count display
        'students':    User.query.filter_by(role='student').count(),
        'teachers':    User.query.filter_by(role='teacher').count(),
        'total_notes': Note.query.count(),
    }
    return render_template('admin_dashboard.html', user=u, teachers=teachers,
                           students=students, recent_notes=rec_notes, stats=stats,
                           subjects=list(SUBJECT_ROUTES.keys()))


@app.route('/admin/add_user', methods=['POST'])
@admin_required
def admin_add_user():
    name    = request.form.get('name','').strip()
    email   = request.form.get('email','').strip()
    pw      = request.form.get('password','').strip()
    role    = request.form.get('role','').strip()          # 'student' or 'teacher'
    subject = request.form.get('subject','').strip()       # teachers only

    if not all([name, email, pw, role]):
        return jsonify({'error':'All fields required'}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({'error':'Email already exists'}), 400

    u = User(name=name, email=email, role=role,
             assigned_subject=subject if role=='teacher' else None)
    u.set_password(pw)
    db.session.add(u)
    db.session.commit()
    return jsonify({'success': True, 'id': u.id, 'name': u.name,
                    'email': u.email, 'role': u.role,
                    'subject': u.assigned_subject or ''})


@app.route('/admin/assign', methods=['POST'])
@admin_required
def assign_subject():
    teacher_id = request.form.get('teacher_id', type=int)
    subject    = request.form.get('subject','').strip()
    teacher = User.query.filter_by(id=teacher_id, role='teacher').first()
    if not teacher: return jsonify({'error':'Teacher not found'}), 404
    teacher.assigned_subject = subject or None
    db.session.commit()
    return jsonify({'success': True, 'subject': subject or 'Not Assigned',
                    'name': teacher.name})


@app.route('/admin/users/delete/<int:user_id>', methods=['POST'])
@admin_required
def delete_user(user_id):
    u = User.query.get_or_404(user_id)
    if u.role == 'admin': return jsonify({'error':'Cannot delete admin'}), 403
    db.session.delete(u)
    db.session.commit()
    return jsonify({'success': True})

# ─── Profile ──────────────────────────────────────────────────────────────────

@app.route('/profile', methods=['GET','POST'])
@login_required
def profile():
    sess     = session['user']
    user_obj = User.query.get_or_404(sess['id'])
    error = success = None

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'update_info':
            name  = request.form.get('name','').strip()
            bio   = request.form.get('bio','').strip()
            color = request.form.get('avatar_color','#3b82f6').strip()
            if not name:
                error = "Name cannot be empty."
            else:
                user_obj.name = name; user_obj.bio = bio; user_obj.avatar_color = color
                db.session.commit()
                session['user'] = user_obj.to_session()
                success = "Profile updated!"
        elif action == 'change_password':
            cur = request.form.get('current_password','')
            new = request.form.get('new_password','')
            con = request.form.get('confirm_password','')
            if not user_obj.check_password(cur):   error = "Current password incorrect."
            elif len(new) < 6:                      error = "Password min 6 characters."
            elif new != con:                        error = "Passwords do not match."
            else:
                user_obj.set_password(new); db.session.commit()
                success = "Password changed!"

    notes_uploaded = Note.query.filter_by(uploaded_by_id=user_obj.id).count()
    recent_notes   = Note.query.filter_by(uploaded_by_id=user_obj.id)\
                               .order_by(Note.uploaded_at.desc()).limit(5).all()
    return render_template('profile.html', user=sess, user_obj=user_obj,
                           notes_uploaded=notes_uploaded, recent_notes=recent_notes,
                           error=error, success=success)

# ─── AI Study Tools ──────────────────────────────────────────────────────────

# Allowed file types for AI analysis (broader than note uploads)
AI_ALLOWED_EXTENSIONS = {'pdf', 'txt', 'md', 'docx'}

def ai_allowed_file(fn):
    return '.' in fn and fn.rsplit('.', 1)[1].lower() in AI_ALLOWED_EXTENSIONS


@app.route('/ai', methods=['GET'])
@login_required
def ai_tools():
    """AI Study Tools landing page."""
    return render_template('ai_tools.html', user=session['user'])


@app.route('/ai/analyse', methods=['POST'])
@login_required
def ai_analyse():
    """
    Accepts a file upload + difficulty level.
    Returns JSON with summary and questions.

    Expected form fields:
      - file        : the uploaded PDF/TXT/DOCX
      - difficulty  : 'easy' | 'medium' | 'hard'  (default: medium)
    """
    from ai import extract_text, summarize_notes, generate_questions

    file       = request.files.get('file')
    difficulty = request.form.get('difficulty', 'medium')

    # ── Validate ──────────────────────────────────────────────
    if not file or file.filename == '':
        return jsonify({'error': 'No file uploaded.'}), 400

    if not ai_allowed_file(file.filename):
        return jsonify({'error': 'Unsupported file type. Use PDF, TXT, MD, or DOCX.'}), 400

    if difficulty not in ('easy', 'medium', 'hard'):
        difficulty = 'medium'

    # ── Save temp file ─────────────────────────────────────────
    import tempfile, os
    orig_name  = secure_filename(file.filename)
    ext        = orig_name.rsplit('.', 1)[-1].lower() if '.' in orig_name else 'txt'
    tmp_dir    = tempfile.mkdtemp()
    tmp_path   = os.path.join(tmp_dir, f"upload.{ext}")

    try:
        file.save(tmp_path)

        # ── Extract text ───────────────────────────────────────
        try:
            text = extract_text(tmp_path)
        except Exception as e:
            return jsonify({'error': f'Could not read file: {str(e)}'}), 422

        if len(text.strip()) < 50:
            return jsonify({'error': 'File appears to be empty or unreadable.'}), 422

        # ── Generate summary + questions ───────────────────────
        summary   = summarize_notes(text, difficulty)
        questions = generate_questions(text, difficulty)

        return jsonify({
            'success':    True,
            'difficulty': difficulty,
            'word_count': len(text.split()),
            'summary':    summary,
            'questions':  questions,
            'ai_powered': not questions.get('_fallback', False),
        })

    finally:
        # Always clean up the temp file
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ─── Init ─────────────────────────────────────────────────────────────────────

def init_db():
    """Create tables and seed the one admin account."""
    db.create_all()
    if not User.query.filter_by(email='sol@college.com').first():
        admin = User(name='Admin', email='sol@college.com', role='admin')
        admin.set_password('pahadi09')
        db.session.add(admin)
        db.session.commit()
        print("Admin account created: sol@college.com / pahadi09")

with app.app_context():
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    init_db()

if __name__ == '__main__':
    app.run(debug=True)
