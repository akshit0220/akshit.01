import os, sqlite3, secrets, io
from functools import wraps
from datetime import date, datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file, abort
from werkzeug.security import generate_password_hash, check_password_hash

try:
    import qrcode
except ImportError:
    qrcode = None

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.environ.get('GYM_DATABASE_PATH', os.path.join(BASE_DIR, 'gym.db'))
app = Flask(__name__)
app.secret_key = os.environ.get('GYM_SECRET_KEY', 'change-this-secret-key-before-deployment')
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
# Secure cookies are enabled automatically when deployed behind HTTPS.
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('GYM_COOKIE_SECURE', '').lower() in ('1', 'true', 'yes')
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=8)


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')
    return con


def init_db():
    con = db()
    con.executescript('''
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
      password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','member','trainer','receptionist')),
      active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS members (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER UNIQUE,
      name TEXT NOT NULL, email TEXT, phone TEXT, dob TEXT, gender TEXT,
      address TEXT, emergency_contact TEXT, qr_token TEXT UNIQUE NOT NULL,
      joined_on TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
      FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS plans (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
      duration_days INTEGER NOT NULL, price REAL NOT NULL, description TEXT DEFAULT '', active INTEGER DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS memberships (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, plan_id INTEGER NOT NULL,
      start_date TEXT NOT NULL, end_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
      FOREIGN KEY(member_id) REFERENCES members(id), FOREIGN KEY(plan_id) REFERENCES plans(id)
    );
    CREATE TABLE IF NOT EXISTS trainers (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER UNIQUE,
      name TEXT NOT NULL, email TEXT, phone TEXT, specialty TEXT, bio TEXT,
      FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS trainer_assignments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, trainer_id INTEGER NOT NULL, member_id INTEGER NOT NULL,
      assigned_on TEXT NOT NULL, UNIQUE(trainer_id, member_id),
      FOREIGN KEY(trainer_id) REFERENCES trainers(id), FOREIGN KEY(member_id) REFERENCES members(id)
    );
    CREATE TABLE IF NOT EXISTS attendance (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL,
      attendance_date TEXT NOT NULL, check_in TEXT NOT NULL, check_out TEXT,
      method TEXT NOT NULL DEFAULT 'manual', recorded_by INTEGER,
      UNIQUE(member_id, attendance_date), FOREIGN KEY(member_id) REFERENCES members(id)
    );
    CREATE TABLE IF NOT EXISTS payments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL,
      membership_id INTEGER, amount REAL NOT NULL, method TEXT NOT NULL,
      reference TEXT, paid_on TEXT NOT NULL, notes TEXT DEFAULT '',
      FOREIGN KEY(member_id) REFERENCES members(id), FOREIGN KEY(membership_id) REFERENCES memberships(id)
    );
    CREATE TABLE IF NOT EXISTS workouts (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, trainer_id INTEGER,
      title TEXT NOT NULL, details TEXT NOT NULL, target_date TEXT, status TEXT DEFAULT 'assigned',
      created_at TEXT NOT NULL, FOREIGN KEY(member_id) REFERENCES members(id),
      FOREIGN KEY(trainer_id) REFERENCES trainers(id)
    );
    CREATE TABLE IF NOT EXISTS diet_plans (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, trainer_id INTEGER,
      title TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL,
      FOREIGN KEY(member_id) REFERENCES members(id), FOREIGN KEY(trainer_id) REFERENCES trainers(id)
    );
    CREATE TABLE IF NOT EXISTS progress (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, recorded_on TEXT NOT NULL,
      weight REAL, body_fat REAL, notes TEXT DEFAULT '', FOREIGN KEY(member_id) REFERENCES members(id)
    );
    CREATE TABLE IF NOT EXISTS feedback (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, subject TEXT NOT NULL,
      message TEXT NOT NULL, status TEXT DEFAULT 'open', created_at TEXT NOT NULL,
      FOREIGN KEY(member_id) REFERENCES members(id)
    );
    CREATE TABLE IF NOT EXISTS expenses (
      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT,
      amount REAL NOT NULL, spent_on TEXT NOT NULL, notes TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS appointments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, trainer_id INTEGER,
      appointment_at TEXT NOT NULL, purpose TEXT DEFAULT '', status TEXT DEFAULT 'pending',
      FOREIGN KEY(member_id) REFERENCES members(id), FOREIGN KEY(trainer_id) REFERENCES trainers(id)
    );
    CREATE TABLE IF NOT EXISTS notices (
      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL,
      created_at TEXT NOT NULL, created_by INTEGER
    );
    ''')
    # Starter plans and demo accounts make the first run immediately testable.
    if con.execute('SELECT COUNT(*) FROM plans').fetchone()[0] == 0:
        con.executemany('INSERT INTO plans(name,duration_days,price,description) VALUES(?,?,?,?)', [
            ('Monthly', 30, 1500, '30-day gym access'),
            ('Quarterly', 90, 4000, '90-day gym access'),
            ('Half Yearly', 180, 7000, '180-day gym access'),
            ('Yearly', 365, 12000, '365-day gym access')])
    demos = [('admin','admin123','admin'),('reception','reception123','receptionist'),
             ('trainer','trainer123','trainer'),('member','member123','member')]
    for username, password, role in demos:
        if not con.execute('SELECT id FROM users WHERE username=?',(username,)).fetchone():
            con.execute('INSERT INTO users(username,password_hash,role) VALUES(?,?,?)',
                        (username,generate_password_hash(password),role))
    # Demo member/trainer records link to the demo logins.
    admin_member = con.execute("SELECT id FROM users WHERE username='member'").fetchone()['id']
    if not con.execute('SELECT id FROM members WHERE user_id=?',(admin_member,)).fetchone():
        con.execute('INSERT INTO members(user_id,name,email,phone,qr_token,joined_on) VALUES(?,?,?,?,?,?)',
                    (admin_member,'Demo Member','member@example.com','9999999999',secrets.token_urlsafe(24),date.today().isoformat()))
    trainer_user = con.execute("SELECT id FROM users WHERE username='trainer'").fetchone()['id']
    if not con.execute('SELECT id FROM trainers WHERE user_id=?',(trainer_user,)).fetchone():
        con.execute('INSERT INTO trainers(user_id,name,email,phone,specialty) VALUES(?,?,?,?,?)',
                    (trainer_user,'Demo Trainer','trainer@example.com','8888888888','Strength & Conditioning'))
    con.commit(); con.close()


def current_user():
    if not session.get('user_id'): return None
    con=db(); u=con.execute('SELECT * FROM users WHERE id=? AND active=1',(session['user_id'],)).fetchone(); con.close(); return u


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not current_user(): return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapped


def roles_required(*roles):
    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapped(*args, **kwargs):
            u=current_user()
            if u['role'] not in roles: abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return deco


def member_for_user(user_id):
    con=db(); row=con.execute('SELECT * FROM members WHERE user_id=?',(user_id,)).fetchone(); con.close(); return row


def trainer_for_user(user_id):
    con=db(); row=con.execute('SELECT * FROM trainers WHERE user_id=?',(user_id,)).fetchone(); con.close(); return row


def page(title, **kwargs):
    return render_template('page.html', title=title, **kwargs)


@app.context_processor
def inject_globals():
    return {'logged_user': current_user(), 'today': date.today().isoformat()}


@app.route('/')
def index():
    if not current_user(): return redirect(url_for('login'))
    return redirect(url_for('dashboard'))


@app.route('/login', methods=['GET','POST'])
def login():
    if request.method=='POST':
        username=request.form.get('username','').strip().lower()
        password=request.form.get('password','')
        selected_role=request.form.get('login_role','').strip().lower()
        allowed_roles=('admin','member','receptionist','trainer')
        con=db()
        u=con.execute('SELECT * FROM users WHERE username=? AND active=1',(username,)).fetchone()
        con.close()
        if selected_role not in allowed_roles:
            flash('Please choose your login type.','error')
        elif u and u['role']==selected_role and check_password_hash(u['password_hash'],password):
            session.clear()
            session.permanent=True
            session['user_id']=u['id']
            flash('Welcome back!','success')
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username, password, or login type. Please select the correct portal.','error')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear(); flash('You have been logged out.','success'); return redirect(url_for('login'))


@app.route('/dashboard')
@login_required
def dashboard():
    u=current_user(); con=db()
    if u['role']=='member':
        m=con.execute('SELECT * FROM members WHERE user_id=?',(u['id'],)).fetchone()
        if not m: con.close(); return page('Member profile', message='Your member profile has not been linked yet.')
        membership=con.execute('''SELECT ms.*,p.name plan_name,p.price FROM memberships ms JOIN plans p ON p.id=ms.plan_id WHERE ms.member_id=? ORDER BY ms.id DESC LIMIT 1''',(m['id'],)).fetchone()
        attendance=con.execute('SELECT COUNT(*) FROM attendance WHERE member_id=?',(m['id'],)).fetchone()[0]
        payments=con.execute('SELECT * FROM payments WHERE member_id=? ORDER BY id DESC LIMIT 5',(m['id'],)).fetchall()
        workouts=con.execute('SELECT * FROM workouts WHERE member_id=? ORDER BY id DESC LIMIT 5',(m['id'],)).fetchall()
        notices=con.execute('SELECT * FROM notices ORDER BY id DESC LIMIT 5').fetchall()
        con.close(); return page('My dashboard', member=m,membership=membership,attendance=attendance,payments=payments,workouts=workouts,notices=notices)
    if u['role']=='trainer':
        t=con.execute('SELECT * FROM trainers WHERE user_id=?',(u['id'],)).fetchone()
        assigned=con.execute('''SELECT m.* FROM members m JOIN trainer_assignments a ON a.member_id=m.id WHERE a.trainer_id=? ORDER BY m.name''',(t['id'],)).fetchall() if t else []
        workouts=con.execute('SELECT * FROM workouts WHERE trainer_id=? ORDER BY id DESC LIMIT 8',(t['id'],)).fetchall() if t else []
        appointments=con.execute('SELECT a.*,m.name member_name FROM appointments a JOIN members m ON m.id=a.member_id WHERE a.trainer_id=? ORDER BY appointment_at LIMIT 8',(t['id'],)).fetchall() if t else []
        con.close(); return page('Trainer dashboard',trainer=t,assigned=assigned,workouts=workouts,appointments=appointments)
    stats={
      'members':con.execute("SELECT COUNT(*) FROM members").fetchone()[0],
      'active':con.execute("SELECT COUNT(*) FROM memberships WHERE status='active' AND end_date>=?",(date.today().isoformat(),)).fetchone()[0],
      'today':con.execute('SELECT COUNT(*) FROM attendance WHERE attendance_date=?',(date.today().isoformat(),)).fetchone()[0],
      'revenue':con.execute('SELECT COALESCE(SUM(amount),0) FROM payments').fetchone()[0],
      'trainers':con.execute('SELECT COUNT(*) FROM trainers').fetchone()[0],
      'pending':con.execute("SELECT COUNT(*) FROM feedback WHERE status='open'").fetchone()[0]}
    recent=con.execute('SELECT * FROM members ORDER BY id DESC LIMIT 6').fetchall()
    expiring=con.execute('''SELECT m.name,ms.end_date FROM memberships ms JOIN members m ON m.id=ms.member_id WHERE ms.end_date BETWEEN ? AND ? AND ms.status='active' ORDER BY ms.end_date''',(date.today().isoformat(),(date.today()+timedelta(days=7)).isoformat())).fetchall()
    con.close(); return page('Management dashboard',stats=stats,recent=recent,expiring=expiring)


@app.route('/members',methods=['GET','POST'])
@roles_required('admin','receptionist')
def members():
    con=db()
    if request.method=='POST':
        name=request.form.get('name','').strip()
        username=request.form.get('username','').strip().lower()
        password=request.form.get('password','')
        plan_id=request.form.get('plan_id','').strip()
        payment_method=request.form.get('payment_method','').strip().lower()
        try:
            payment_amount=float(request.form.get('payment_amount','0'))
            plan=con.execute('SELECT * FROM plans WHERE id=? AND active=1',(plan_id,)).fetchone()
            if not name or not username or len(password)<6:
                raise ValueError('Name, username and a password of at least 6 characters are required.')
            if con.execute('SELECT id FROM users WHERE username=?',(username,)).fetchone():
                raise ValueError('Username already exists.')
            if not plan:
                raise ValueError('Select an active membership plan.')
            if payment_amount <= 0:
                raise ValueError('A payment amount greater than ₹0 is required to register a member.')
            if payment_method not in ('cash','card','upi','bank transfer'):
                raise ValueError('Select a valid payment method.')

            cur=con.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?, 'member')",
                            (username,generate_password_hash(password)))
            member_cur=con.execute('''INSERT INTO members(user_id,name,email,phone,dob,gender,address,emergency_contact,qr_token,joined_on)
                VALUES(?,?,?,?,?,?,?,?,?,?)''',
                (cur.lastrowid,name,request.form.get('email'),request.form.get('phone'),
                 request.form.get('dob'),request.form.get('gender'),request.form.get('address'),
                 request.form.get('emergency_contact'),secrets.token_urlsafe(24),date.today().isoformat()))
            member_id=member_cur.lastrowid
            start_date=date.today()
            end_date=start_date+timedelta(days=plan['duration_days'])
            membership_cur=con.execute('''INSERT INTO memberships(member_id,plan_id,start_date,end_date,status)
                VALUES(?,?,?,?, 'active')''',
                (member_id,plan['id'],start_date.isoformat(),end_date.isoformat()))
            con.execute('''INSERT INTO payments(member_id,membership_id,amount,method,paid_on,notes)
                VALUES(?,?,?,?,?,?)''',
                (member_id,membership_cur.lastrowid,payment_amount,payment_method,
                 date.today().isoformat(),'Initial membership payment'))
            con.commit()
            flash(f'Member created, membership activated and payment of ₹{payment_amount:.2f} recorded.','success')
        except (ValueError,sqlite3.IntegrityError) as exc:
            con.rollback()
            flash(str(exc) or 'Member could not be created. Check the details and payment.','error')
        finally:
            con.close()
        return redirect(url_for('members'))
    rows=con.execute('''SELECT m.*,u.username, (SELECT ms.end_date FROM memberships ms WHERE ms.member_id=m.id ORDER BY ms.id DESC LIMIT 1) expiry FROM members m LEFT JOIN users u ON u.id=m.user_id ORDER BY m.id DESC''').fetchall()
    plans_for_form=con.execute('SELECT * FROM plans WHERE active=1 ORDER BY price').fetchall()
    con.close()
    return page('Members',members=rows,plans_for_form=plans_for_form)


@app.route('/members/<int:mid>/membership',methods=['POST'])
@roles_required('admin','receptionist')
def assign_membership(mid):
    con=db(); m=con.execute('SELECT * FROM members WHERE id=?',(mid,)).fetchone(); p=con.execute('SELECT * FROM plans WHERE id=? AND active=1',(request.form.get('plan_id'),)).fetchone()
    if not m or not p: con.close(); flash('Member or plan not found.','error'); return redirect(url_for('members'))
    start=request.form.get('start_date') or date.today().isoformat(); end=(date.fromisoformat(start)+timedelta(days=p['duration_days'])).isoformat()
    cur=con.execute('INSERT INTO memberships(member_id,plan_id,start_date,end_date,status) VALUES(?,?,?,?,?)',(mid,p['id'],start,end,'active'))
    con.execute('UPDATE members SET status=\'active\' WHERE id=?',(mid,)); con.commit(); con.close(); flash(f"Membership assigned. Valid until {end}.",'success'); return redirect(url_for('payments',member_id=mid,membership_id=cur.lastrowid))


@app.route('/members/<int:mid>/renew',methods=['POST'])
@roles_required('admin','receptionist')
def renew_membership(mid):
    con=db(); m=con.execute('SELECT * FROM members WHERE id=?',(mid,)).fetchone(); p=con.execute('SELECT * FROM plans WHERE id=? AND active=1',(request.form.get('plan_id'),)).fetchone()
    if not m or not p:
        con.close(); flash('Member or plan not found.','error'); return redirect(url_for('members'))
    last=con.execute('SELECT end_date FROM memberships WHERE member_id=? ORDER BY end_date DESC LIMIT 1',(mid,)).fetchone()
    start=date.today()
    if last:
        try:
            previous=date.fromisoformat(last['end_date'])
            if previous>=start: start=previous+timedelta(days=1)
        except ValueError: pass
    end=start+timedelta(days=p['duration_days'])
    con.execute("INSERT INTO memberships(member_id,plan_id,start_date,end_date,status) VALUES(?,?,?,?, 'active')",(mid,p['id'],start.isoformat(),end.isoformat()))
    con.execute("UPDATE members SET status='active' WHERE id=?",(mid,)); con.commit(); con.close()
    flash(f'Membership renewed through {end.isoformat()}.','success'); return redirect(url_for('members'))


@app.route('/plans',methods=['GET','POST'])
@roles_required('admin')
def plans():
    con=db()
    if request.method=='POST':
        try:
            con.execute('INSERT INTO plans(name,duration_days,price,description) VALUES(?,?,?,?)',(request.form['name'].strip(),int(request.form['duration_days']),float(request.form['price']),request.form.get('description',''))); con.commit(); flash('Plan created.','success')
        except (ValueError,sqlite3.IntegrityError): flash('Enter valid plan details. Plan names must be unique.','error')
        con.close(); return redirect(url_for('plans'))
    rows=con.execute('SELECT * FROM plans ORDER BY active DESC,price').fetchall(); con.close(); return page('Membership plans',plans=rows)


@app.route('/trainers',methods=['GET','POST'])
@roles_required('admin')
def trainers():
    con=db()
    if request.method=='POST':
        name=request.form.get('name','').strip(); username=request.form.get('username','').strip().lower(); password=request.form.get('password','')
        if not name or not username or len(password)<6: flash('Name, username and password (minimum 6 characters) are required.','error')
        elif con.execute('SELECT id FROM users WHERE username=?',(username,)).fetchone(): flash('Username already exists.','error')
        else:
            cur=con.execute('INSERT INTO users(username,password_hash,role) VALUES(?,?,\'trainer\')',(username,generate_password_hash(password)))
            con.execute('INSERT INTO trainers(user_id,name,email,phone,specialty,bio) VALUES(?,?,?,?,?,?)',(cur.lastrowid,name,request.form.get('email'),request.form.get('phone'),request.form.get('specialty'),request.form.get('bio'))); con.commit(); flash('Trainer account created.','success')
        con.close(); return redirect(url_for('trainers'))
    rows=con.execute('SELECT t.*,u.username FROM trainers t LEFT JOIN users u ON u.id=t.user_id ORDER BY t.name').fetchall(); con.close(); return page('Trainers',trainers=rows)


@app.route('/assign-trainer',methods=['GET','POST'])
@roles_required('admin')
def assign_trainer():
    con=db()
    if request.method=='POST':
        try:
            con.execute('INSERT OR IGNORE INTO trainer_assignments(trainer_id,member_id,assigned_on) VALUES(?,?,?)',(int(request.form['trainer_id']),int(request.form['member_id']),date.today().isoformat())); con.commit(); flash('Trainer assignment saved.','success')
        except (ValueError,sqlite3.IntegrityError): flash('Please select a valid trainer and member.','error')
        con.close(); return redirect(url_for('assign_trainer'))
    ts=con.execute('SELECT * FROM trainers ORDER BY name').fetchall(); ms=con.execute('SELECT * FROM members ORDER BY name').fetchall(); links=con.execute('SELECT a.*,t.name trainer_name,m.name member_name FROM trainer_assignments a JOIN trainers t ON t.id=a.trainer_id JOIN members m ON m.id=a.member_id ORDER BY a.id DESC').fetchall(); con.close()
    return page('Trainer assignments',trainers=ts,members=ms,assignments=links)


@app.route('/attendance',methods=['GET','POST'])
@roles_required('admin','receptionist')
def attendance():
    con=db()
    if request.method=='POST':
        token=request.form.get('qr_token','').strip(); member_id=request.form.get('member_id')
        m=con.execute('SELECT * FROM members WHERE qr_token=?',(token,)).fetchone() if token else con.execute('SELECT * FROM members WHERE id=?',(member_id,)).fetchone()
        if not m: flash('Member QR/token not recognized.','error')
        else:
            active=con.execute("SELECT id FROM memberships WHERE member_id=? AND status='active' AND start_date<=? AND end_date>=? ORDER BY id DESC LIMIT 1",(m['id'],date.today().isoformat(),date.today().isoformat())).fetchone()
            if not active: flash(f"{m['name']} does not have an active membership. Attendance was not recorded.",'error')
            else:
                today=date.today().isoformat(); now=datetime.now().strftime('%H:%M:%S')
                existing=con.execute('SELECT * FROM attendance WHERE member_id=? AND attendance_date=?',(m['id'],today)).fetchone()
                if not existing:
                    con.execute('INSERT INTO attendance(member_id,attendance_date,check_in,method,recorded_by) VALUES(?,?,?,?,?)',(m['id'],today,now,'qr' if token else 'manual',session['user_id'])); con.commit(); flash(f"Check-in recorded for {m['name']} at {now}.",'success')
                elif existing['check_out'] is None:
                    con.execute('UPDATE attendance SET check_out=? WHERE id=?',(now,existing['id'])); con.commit(); flash(f"Check-out recorded for {m['name']} at {now}.",'success')
                else: flash(f"{m['name']} has already completed today's check-in and check-out.",'error')
        con.close(); return redirect(url_for('attendance'))
    rows=con.execute('''SELECT a.*,m.name member_name,m.phone FROM attendance a JOIN members m ON m.id=a.member_id ORDER BY a.attendance_date DESC,a.check_in DESC LIMIT 150''').fetchall(); ms=con.execute('SELECT id,name FROM members ORDER BY name').fetchall(); con.close(); return page('QR attendance',records=rows,members=ms)


@app.route('/my-qr')
@roles_required('member')
def my_qr():
    m=member_for_user(session['user_id'])
    if not m: abort(404)
    return page('My gym QR code',member=m)


@app.route('/qr/<int:mid>.png')
@login_required
def qr_image(mid):
    u=current_user(); con=db(); m=con.execute('SELECT * FROM members WHERE id=?',(mid,)).fetchone(); con.close()
    if not m: abort(404)
    if u['role']=='member' and m['user_id']!=u['id']: abort(403)
    if u['role'] not in ('admin','receptionist','member'): abort(403)
    if not qrcode: abort(503, 'Install qrcode[pil] to generate QR images.')
    img=qrcode.make(m['qr_token']); buf=io.BytesIO(); img.save(buf,format='PNG'); buf.seek(0); return send_file(buf,mimetype='image/png',download_name=f'member-{mid}-qr.png')


@app.route('/payments',methods=['GET','POST'])
@roles_required('admin','receptionist')
def payments():
    con=db()
    if request.method=='POST':
        try:
            amount=float(request.form.get('amount','0')); mid=int(request.form.get('member_id')); membership_id=request.form.get('membership_id') or None
            if amount<=0: raise ValueError()
            con.execute('INSERT INTO payments(member_id,membership_id,amount,method,reference,paid_on,notes) VALUES(?,?,?,?,?,?,?)',(mid,membership_id,amount,request.form.get('method','cash'),request.form.get('reference'),request.form.get('paid_on') or date.today().isoformat(),request.form.get('notes',''))); con.commit(); flash('Payment recorded.','success')
        except (ValueError,sqlite3.IntegrityError): flash('Please enter valid payment details.','error')
        con.close(); return redirect(url_for('payments'))
    rows=con.execute('SELECT p.*,m.name member_name FROM payments p JOIN members m ON m.id=p.member_id ORDER BY p.id DESC LIMIT 200').fetchall(); ms=con.execute('SELECT id,name FROM members ORDER BY name').fetchall(); con.close(); return page('Payments',payments=rows,members=ms)


@app.route('/my-account')
@roles_required('member')
def my_account():
    m=member_for_user(session['user_id']); con=db()
    membership=con.execute('''SELECT ms.*,p.name plan_name,p.price FROM memberships ms JOIN plans p ON p.id=ms.plan_id WHERE ms.member_id=? ORDER BY ms.id DESC''',(m['id'],)).fetchall()
    payments=con.execute('SELECT * FROM payments WHERE member_id=? ORDER BY id DESC',(m['id'],)).fetchall()
    attendance_rows=con.execute('SELECT * FROM attendance WHERE member_id=? ORDER BY attendance_date DESC LIMIT 60',(m['id'],)).fetchall()
    con.close(); return page('My membership & history',member=m,memberships=membership,payments=payments,attendance_records=attendance_rows)


@app.route('/workouts',methods=['GET','POST'])
@login_required
def workouts():
    u=current_user(); con=db()
    if request.method=='POST':
        if u['role'] not in ('admin','trainer'): abort(403)
        try:
            mid=int(request.form['member_id']); tid=None
            if u['role']=='trainer':
                t=con.execute('SELECT id FROM trainers WHERE user_id=?',(u['id'],)).fetchone(); tid=t['id'] if t else None
                if not tid or not con.execute('SELECT 1 FROM trainer_assignments WHERE trainer_id=? AND member_id=?',(tid,mid)).fetchone(): con.close(); abort(403)
            else: tid=int(request.form['trainer_id']) if request.form.get('trainer_id') else None
            con.execute('INSERT INTO workouts(member_id,trainer_id,title,details,target_date,created_at) VALUES(?,?,?,?,?,?)',(mid,tid,request.form['title'].strip(),request.form['details'].strip(),request.form.get('target_date'),datetime.now().isoformat(timespec='minutes'))); con.commit(); flash('Workout plan assigned.','success')
        except (ValueError,KeyError,sqlite3.IntegrityError): flash('Please complete all required fields.','error')
        con.close(); return redirect(url_for('workouts'))
    if u['role']=='member':
        m=member_for_user(u['id']); rows=con.execute('SELECT w.*,t.name trainer_name FROM workouts w LEFT JOIN trainers t ON t.id=w.trainer_id WHERE w.member_id=? ORDER BY w.id DESC',(m['id'],)).fetchall(); ms=[]; ts=[]
    elif u['role']=='trainer':
        t=trainer_for_user(u['id']); rows=con.execute('SELECT w.*,m.name member_name FROM workouts w JOIN members m ON m.id=w.member_id WHERE w.trainer_id=? ORDER BY w.id DESC',(t['id'],)).fetchall() if t else []; ms=con.execute('SELECT m.* FROM members m JOIN trainer_assignments a ON a.member_id=m.id WHERE a.trainer_id=?',(t['id'],)).fetchall() if t else []; ts=[]
    elif u['role']=='admin':
        rows=con.execute('SELECT w.*,m.name member_name,t.name trainer_name FROM workouts w JOIN members m ON m.id=w.member_id LEFT JOIN trainers t ON t.id=w.trainer_id ORDER BY w.id DESC').fetchall(); ms=con.execute('SELECT * FROM members ORDER BY name').fetchall(); ts=con.execute('SELECT * FROM trainers ORDER BY name').fetchall()
    else: abort(403)
    con.close(); return page('Workout plans',workouts=rows,members=ms,trainers=ts,can_assign=u['role'] in ('admin','trainer'))


@app.route('/diet',methods=['GET','POST'])
@login_required
def diet():
    u=current_user(); con=db()
    if request.method=='POST':
        if u['role'] not in ('admin','trainer'): abort(403)
        mid=int(request.form['member_id']); tid=None
        if u['role']=='trainer':
            t=con.execute('SELECT id FROM trainers WHERE user_id=?',(u['id'],)).fetchone(); tid=t['id'] if t else None
            if not tid or not con.execute('SELECT 1 FROM trainer_assignments WHERE trainer_id=? AND member_id=?',(tid,mid)).fetchone(): con.close(); abort(403)
        else: tid=int(request.form['trainer_id']) if request.form.get('trainer_id') else None
        con.execute('INSERT INTO diet_plans(member_id,trainer_id,title,details,created_at) VALUES(?,?,?,?,?)',(mid,tid,request.form['title'].strip(),request.form['details'].strip(),datetime.now().isoformat(timespec='minutes'))); con.commit(); con.close(); flash('Diet plan assigned.','success'); return redirect(url_for('diet'))
    if u['role']=='member':
        m=member_for_user(u['id']); rows=con.execute('SELECT d.*,t.name trainer_name FROM diet_plans d LEFT JOIN trainers t ON t.id=d.trainer_id WHERE d.member_id=? ORDER BY d.id DESC',(m['id'],)).fetchall(); ms=[]; ts=[]
    elif u['role']=='trainer':
        t=trainer_for_user(u['id']); rows=con.execute('SELECT d.*,m.name member_name FROM diet_plans d JOIN members m ON m.id=d.member_id WHERE d.trainer_id=? ORDER BY d.id DESC',(t['id'],)).fetchall() if t else []; ms=con.execute('SELECT m.* FROM members m JOIN trainer_assignments a ON a.member_id=m.id WHERE a.trainer_id=?',(t['id'],)).fetchall() if t else []; ts=[]
    elif u['role']=='admin':
        rows=con.execute('SELECT d.*,m.name member_name,t.name trainer_name FROM diet_plans d JOIN members m ON m.id=d.member_id LEFT JOIN trainers t ON t.id=d.trainer_id ORDER BY d.id DESC').fetchall(); ms=con.execute('SELECT * FROM members ORDER BY name').fetchall(); ts=con.execute('SELECT * FROM trainers ORDER BY name').fetchall()
    else: abort(403)
    con.close(); return page('Diet plans',diet_plans=rows,members=ms,trainers=ts,can_assign=u['role'] in ('admin','trainer'))


@app.route('/progress',methods=['GET','POST'])
@roles_required('member','admin','trainer')
def progress():
    u=current_user(); con=db()
    if request.method=='POST':
        m=member_for_user(u['id']) if u['role']=='member' else None; mid=m['id'] if m else int(request.form['member_id'])
        if u['role']=='trainer':
            t=trainer_for_user(u['id'])
            if not t or not con.execute('SELECT 1 FROM trainer_assignments WHERE trainer_id=? AND member_id=?',(t['id'],mid)).fetchone(): con.close(); abort(403)
        con.execute('INSERT INTO progress(member_id,recorded_on,weight,body_fat,notes) VALUES(?,?,?,?,?)',(mid,request.form.get('recorded_on') or date.today().isoformat(),float(request.form['weight']) if request.form.get('weight') else None,float(request.form['body_fat']) if request.form.get('body_fat') else None,request.form.get('notes',''))); con.commit(); flash('Progress entry saved.','success'); con.close(); return redirect(url_for('progress'))
    if u['role']=='member':
        m=member_for_user(u['id']); rows=con.execute('SELECT * FROM progress WHERE member_id=? ORDER BY recorded_on DESC',(m['id'],)).fetchall(); ms=[]
    else: rows=con.execute('SELECT p.*,m.name member_name FROM progress p JOIN members m ON m.id=p.member_id ORDER BY p.recorded_on DESC').fetchall(); ms=con.execute('SELECT * FROM members ORDER BY name').fetchall()
    con.close(); return page('Fitness progress',progress_rows=rows,members=ms,is_member=u['role']=='member')


@app.route('/feedback',methods=['GET','POST'])
@login_required
def feedback():
    u=current_user(); con=db()
    if request.method=='POST':
        if u['role']!='member': abort(403)
        m=member_for_user(u['id']); con.execute('INSERT INTO feedback(member_id,subject,message,created_at) VALUES(?,?,?,?)',(m['id'],request.form['subject'].strip(),request.form['message'].strip(),datetime.now().isoformat(timespec='minutes'))); con.commit(); flash('Feedback submitted. Thank you!','success'); con.close(); return redirect(url_for('feedback'))
    if u['role']=='member':
        m=member_for_user(u['id']); rows=con.execute('SELECT * FROM feedback WHERE member_id=? ORDER BY id DESC',(m['id'],)).fetchall()
    elif u['role'] in ('admin','receptionist'): rows=con.execute('SELECT f.*,m.name member_name FROM feedback f JOIN members m ON m.id=f.member_id ORDER BY f.id DESC').fetchall()
    else: abort(403)
    con.close(); return page('Feedback & complaints',feedback_rows=rows,is_member=u['role']=='member')


@app.route('/feedback/<int:fid>/close',methods=['POST'])
@roles_required('admin','receptionist')
def close_feedback(fid):
    con=db(); con.execute("UPDATE feedback SET status='closed' WHERE id=?",(fid,)); con.commit(); con.close(); flash('Feedback marked as closed.','success'); return redirect(url_for('feedback'))


@app.route('/expenses',methods=['GET','POST'])
@roles_required('admin')
def expenses():
    con=db()
    if request.method=='POST':
        try: con.execute('INSERT INTO expenses(title,category,amount,spent_on,notes) VALUES(?,?,?,?,?)',(request.form['title'].strip(),request.form.get('category'),float(request.form['amount']),request.form.get('spent_on') or date.today().isoformat(),request.form.get('notes',''))); con.commit(); flash('Expense saved.','success')
        except (ValueError,KeyError): flash('Enter a valid expense amount and title.','error')
        con.close(); return redirect(url_for('expenses'))
    rows=con.execute('SELECT * FROM expenses ORDER BY spent_on DESC,id DESC').fetchall(); total=con.execute('SELECT COALESCE(SUM(amount),0) FROM expenses').fetchone()[0]; con.close(); return page('Expenses',expenses=rows,total_expenses=total)


@app.route('/appointments',methods=['GET','POST'])
@login_required
def appointments():
    u=current_user(); con=db()
    if request.method=='POST':
        if u['role']!='member': abort(403)
        m=member_for_user(u['id']); tid=int(request.form['trainer_id']) if request.form.get('trainer_id') else None
        con.execute('INSERT INTO appointments(member_id,trainer_id,appointment_at,purpose) VALUES(?,?,?,?)',(m['id'],tid,request.form['appointment_at'],request.form.get('purpose',''))); con.commit(); con.close(); flash('Appointment request submitted.','success'); return redirect(url_for('appointments'))
    if u['role']=='member':
        m=member_for_user(u['id']); rows=con.execute('SELECT a.*,t.name trainer_name FROM appointments a LEFT JOIN trainers t ON t.id=a.trainer_id WHERE a.member_id=? ORDER BY appointment_at DESC',(m['id'],)).fetchall()
    elif u['role']=='trainer':
        t=trainer_for_user(u['id']); rows=con.execute('SELECT a.*,m.name member_name FROM appointments a JOIN members m ON m.id=a.member_id WHERE a.trainer_id=? ORDER BY appointment_at',(t['id'],)).fetchall()
    elif u['role'] in ('admin','receptionist'): rows=con.execute('SELECT a.*,m.name member_name,t.name trainer_name FROM appointments a JOIN members m ON m.id=a.member_id LEFT JOIN trainers t ON t.id=a.trainer_id ORDER BY appointment_at DESC').fetchall()
    else: abort(403)
    ts=con.execute('SELECT * FROM trainers ORDER BY name').fetchall() if u['role']=='member' else []
    con.close(); return page('Appointments',appointments=rows,trainers=ts,is_member=u['role']=='member')


@app.route('/appointments/<int:aid>/status',methods=['POST'])
@roles_required('admin','receptionist','trainer')
def appointment_status(aid):
    status=request.form.get('status')
    if status not in ('approved','rejected','completed'): abort(400)
    con=db()
    if current_user()['role']=='trainer':
        t=con.execute('SELECT id FROM trainers WHERE user_id=?',(session['user_id'],)).fetchone()
        allowed=con.execute('SELECT 1 FROM appointments WHERE id=? AND trainer_id=?',(aid,t['id'])).fetchone() if t else None
        if not allowed: con.close(); abort(403)
    con.execute('UPDATE appointments SET status=? WHERE id=?',(status,aid)); con.commit(); con.close(); flash('Appointment updated.','success'); return redirect(url_for('appointments'))


@app.route('/notices',methods=['GET','POST'])
@login_required
def notices():
    u=current_user(); con=db()
    if request.method=='POST':
        if u['role']!='admin': abort(403)
        con.execute('INSERT INTO notices(title,body,created_at,created_by) VALUES(?,?,?,?)',(request.form['title'].strip(),request.form['body'].strip(),datetime.now().isoformat(timespec='minutes'),u['id'])); con.commit(); flash('Announcement published.','success'); con.close(); return redirect(url_for('notices'))
    rows=con.execute('SELECT * FROM notices ORDER BY id DESC').fetchall(); con.close(); return page('Gym announcements',notices=rows,can_post=u['role']=='admin')


@app.route('/reports')
@roles_required('admin')
def reports():
    con=db(); monthly=con.execute("SELECT substr(paid_on,1,7) month,SUM(amount) revenue FROM payments GROUP BY substr(paid_on,1,7) ORDER BY month DESC LIMIT 12").fetchall()
    methods=con.execute('SELECT method,COUNT(*) count,SUM(amount) total FROM payments GROUP BY method').fetchall()
    attendance_month=con.execute("SELECT substr(attendance_date,1,7) month,COUNT(*) visits FROM attendance GROUP BY substr(attendance_date,1,7) ORDER BY month DESC LIMIT 12").fetchall()
    revenue=con.execute('SELECT COALESCE(SUM(amount),0) FROM payments').fetchone()[0]; expenses_total=con.execute('SELECT COALESCE(SUM(amount),0) FROM expenses').fetchone()[0]
    con.close(); return page('Reports & analytics',monthly=monthly,methods=methods,attendance_month=attendance_month,revenue=revenue,expenses_total=expenses_total)


@app.route('/reports/export/<kind>')
@roles_required('admin')
def export_report(kind):
    import csv
    from flask import make_response
    con=db(); output=io.StringIO(); writer=csv.writer(output)
    specs={
      'attendance':("SELECT m.name,a.attendance_date,a.check_in,a.check_out,a.method FROM attendance a JOIN members m ON m.id=a.member_id ORDER BY a.attendance_date DESC",['Member','Date','Check in','Check out','Method'],'attendance-report.csv'),
      'payments':("SELECT m.name,p.amount,p.method,p.reference,p.paid_on FROM payments p JOIN members m ON m.id=p.member_id ORDER BY p.paid_on DESC",['Member','Amount INR','Method','Reference','Paid on'],'payments-report.csv'),
      'members':("SELECT id,name,email,phone,joined_on,status FROM members ORDER BY id",['ID','Name','Email','Phone','Joined','Status'],'members-report.csv')}
    if kind not in specs: con.close(); abort(404)
    query,headers,filename=specs[kind]; writer.writerow(headers); writer.writerows([tuple(r) for r in con.execute(query).fetchall()]); con.close()
    response=make_response(output.getvalue()); response.headers['Content-Type']='text/csv; charset=utf-8'; response.headers['Content-Disposition']=f'attachment; filename={filename}'; return response


@app.route('/profile',methods=['GET','POST'])
@login_required
def profile():
    u=current_user(); con=db()
    if request.method=='POST':
        newpass=request.form.get('new_password','')
        if newpass:
            if len(newpass)<8: flash('New password must contain at least 8 characters.','error')
            else: con.execute('UPDATE users SET password_hash=? WHERE id=?',(generate_password_hash(newpass),u['id'])); con.commit(); flash('Password updated.','success')
        if u['role']=='member':
            con.execute('UPDATE members SET email=?,phone=?,address=?,emergency_contact=? WHERE user_id=?',(request.form.get('email','').strip(),request.form.get('phone','').strip(),request.form.get('address','').strip(),request.form.get('emergency_contact','').strip(),u['id'])); con.commit(); flash('Profile details updated.','success')
        con.close(); return redirect(url_for('profile'))
    member=member_for_user(u['id']) if u['role']=='member' else None
    con.close(); return page('Account settings',user=u,member=member)


@app.route('/health')
def health():
    return {'status': 'ok'}, 200


@app.errorhandler(403)
def forbidden(_): return page('Access denied',message='You do not have permission to access this page.'),403

@app.errorhandler(404)
def not_found(_): return page('Not found',message='The requested page or record could not be found.'),404

# Initialize schema and demo accounts on both local runs and production WSGI startup.
# This is important because Gunicorn imports app.py instead of executing it as __main__.
init_db()

if __name__=='__main__':
    import socket
    port = int(os.environ.get('PORT', 5000))
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        lan_ip = s.getsockname()[0]
        s.close()
    except OSError:
        lan_ip = '<YOUR-LAPTOP-IP>'
    print('\nGym Management System is starting.')
    print(f'On this laptop: http://127.0.0.1:{port}')
    print(f'On another device on the same Wi-Fi: http://{lan_ip}:{port}')
    print('Keep this window open while using GymOS. Press Ctrl+C to stop.\n')
    app.run(host='0.0.0.0', port=port, debug=False)
