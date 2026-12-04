import os, sqlite3, re, secrets, hmac, io
from datetime import date, datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
app=Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path,exist_ok=True)
key=os.path.join(app.instance_path,'secret')
if not os.path.exists(key):
    with open(key,'w') as f:f.write(secrets.token_hex(32))
app.secret_key=os.environ.get('SECRET_KEY') or open(key).read()
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',MAX_CONTENT_LENGTH=16*1024*1024)
def db():
    c=sqlite3.connect(os.path.join(app.instance_path,'ycm.db'));c.row_factory=sqlite3.Row;return c
with db() as c:
    c.executescript('''CREATE TABLE IF NOT EXISTS members(id INTEGER PRIMARY KEY, number TEXT UNIQUE, name TEXT, phone TEXT UNIQUE, password TEXT, dob TEXT, gender TEXT, region TEXT, district TEXT, ward TEXT, email TEXT, education TEXT, occupation TEXT, interest TEXT, joined TEXT, role TEXT DEFAULT 'member'); CREATE TABLE IF NOT EXISTS content(id INTEGER PRIMARY KEY, kind TEXT, title TEXT, body TEXT, fee INTEGER DEFAULT 0, event_date TEXT, material TEXT); CREATE TABLE IF NOT EXISTS enroll(member INTEGER, course INTEGER, UNIQUE(member,course)); CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, member INTEGER, course INTEGER, amount INTEGER, reference TEXT UNIQUE, status TEXT DEFAULT 'Pending'); CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,name TEXT,phone TEXT,body TEXT); CREATE TABLE IF NOT EXISTS counters(year INTEGER PRIMARY KEY,n INTEGER);''')
    if not c.execute('SELECT 1 FROM members WHERE role="admin"').fetchone() and os.environ.get('ADMIN_PHONE') and os.environ.get('ADMIN_PASSWORD'):
        c.execute('INSERT INTO members(name,phone,password,role) VALUES(?,?,?,?)',('Administrator',os.environ['ADMIN_PHONE'],generate_password_hash(os.environ['ADMIN_PASSWORD']),'admin'))
    if not c.execute('SELECT 1 FROM content WHERE kind="courses"').fetchone():
        for title in ['Ujasiriamali','Painting and Decoration','Digital Marketing','Life Skills','Garden Design','Project Management','Women Beauty']:
            c.execute('INSERT INTO content(kind,title,body) VALUES(?,?,?)',('courses',title,'Taarifa za mafunzo zitatangazwa na msimamizi.'))
with db() as c:
    if 'active' not in [r['name'] for r in c.execute('PRAGMA table_info(members)')]:
        c.execute('ALTER TABLE members ADD COLUMN active INTEGER NOT NULL DEFAULT 1')
    c.executescript("""CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY, member INTEGER, body TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY, member INTEGER, body TEXT, reply TEXT DEFAULT '', created TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE IF NOT EXISTS attendance(member INTEGER, day TEXT, status TEXT, PRIMARY KEY(member,day));""")
    c.execute('UPDATE content SET fee=10000 WHERE kind="courses"')
KINDS={'about':'Kuhusu sisi','contacts':'Taarifa za mawasiliano','courses':'Kozi','projects':'Miradi','leaders':'Viongozi','schedule':'Ratiba','news':'Matangazo'}
def age(d):
    if not d:return ''
    b=date.fromisoformat(d);t=date.today();return t.year-b.year-((t.month,t.day)<(b.month,b.day))
@app.context_processor
def context():
    if 'csrf' not in session:session['csrf']=secrets.token_hex(24)
    return dict(csrf=session['csrf'],kinds=KINDS,age=age,today=date.today().isoformat())
@app.before_request
def protect():
    if request.method=='POST' and not hmac.compare_digest(session.get('csrf','!'),request.form.get('csrf','')):abort(400)
def auth(admin=False):
    def deco(fn):
        @wraps(fn)
        def wrapped(*a,**kw):
            if not session.get('uid'):return redirect(url_for('login'))
            with db() as c: user=c.execute('SELECT role,active FROM members WHERE id=?',(session['uid'],)).fetchone()
            if not user or not user['active']:
                session.clear();return redirect(url_for('login'))
            if admin and user['role']!='admin':abort(403)
            return fn(*a,**kw)
        return wrapped
    return deco
@app.route('/')
def home():
    with db() as c: news=c.execute('SELECT * FROM content WHERE kind="news" ORDER BY id DESC LIMIT 4').fetchall();courses=c.execute('SELECT * FROM content WHERE kind="courses" LIMIT 3').fetchall()
    return render_template('home.html',news=news,courses=courses)
@app.route('/about')
def about():return redirect(url_for('section',kind='about'))
@app.route('/section/<kind>')
def section(kind):
    if kind not in KINDS:abort(404)
    with db() as c:rows=c.execute('SELECT * FROM content WHERE kind=? ORDER BY id DESC',(kind,)).fetchall()
    return render_template('section.html',rows=rows,kind=kind,title=KINDS[kind])
@app.route('/register',methods=['GET','POST'])
def register():
    if request.method=='POST':
        f=request.form
        try:
            if not re.fullmatch(r'\+255\d{9}',f['phone']) or len(f['password'])<8 or f['password']!=f['confirm'] or not f['name'].strip() or not f.get('consent') or not 0<=age(f['dob'])<=120 or f['dob']>date.today().isoformat():raise ValueError()
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                selected = set(f.getlist('course_ids'))
                available = {str(x['id']): x['title'] for x in c.execute('SELECT id,title FROM content WHERE kind="courses"')}
                if not selected <= available.keys(): raise ValueError()
                y=date.today().year;c.execute('INSERT INTO counters VALUES(?,1) ON CONFLICT(year) DO UPDATE SET n=n+1',(y,));n=c.execute('SELECT n FROM counters WHERE year=?',(y,)).fetchone()[0];number=f'YCM/{y}/BVK{n:03d}'
                cur=c.execute('INSERT INTO members(number,name,phone,password,dob,gender,region,district,ward,email,education,occupation,interest,joined) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(number,f['name'],f['phone'],generate_password_hash(f['password']),f['dob'],*[f.get(k,'') for k in ['gender','region','district','ward','email','education','occupation']],', '.join(available[i] for i in sorted(selected)),date.today().isoformat()));uid=cur.lastrowid
                c.executemany('INSERT INTO enroll VALUES(?,?)',[(uid,int(i)) for i in selected])
            session.clear();session.update(uid=uid,role='member');flash('Usajili umekamilika: '+number);return redirect(url_for('portal'))
        except (ValueError,sqlite3.IntegrityError):flash('Hakiki taarifa, tarehe, simu isiyojirudia na password yenye angalau herufi 8.')
    with db() as c: courses=c.execute('SELECT * FROM content WHERE kind="courses" ORDER BY title').fetchall()
    return render_template('register.html',courses=courses)
@app.route('/login',methods=['GET','POST'])
def login():
    if request.method=='POST':
        with db() as c:u=c.execute('SELECT * FROM members WHERE phone=?',(request.form['phone'],)).fetchone()
        if u and u['active'] and check_password_hash(u['password'],request.form['password']):
            session.clear();session.update(uid=u['id'],role=u['role']);return redirect(url_for('admin' if u['role']=='admin' else 'portal'))
        flash('Simu au nenosiri si sahihi.')
    return render_template('login.html')
@app.post('/logout')
def logout():session.clear();return redirect('/')
@app.route('/portal')
@auth()
def portal():
    with db() as c:
        u=c.execute('SELECT * FROM members WHERE id=?',(session['uid'],)).fetchone();courses=c.execute('SELECT content.* FROM content JOIN enroll ON content.id=enroll.course WHERE enroll.member=?',(u['id'],)).fetchall();payments=c.execute('SELECT payments.*,content.title FROM payments JOIN content ON content.id=payments.course WHERE member=?',(u['id'],)).fetchall()
    return render_template('portal.html',u=u,courses=courses,payments=payments)
@app.post('/enroll-many')
@auth()
def enroll_many():
    if session.get('role') != 'member': abort(403)
    selected=set(request.form.getlist('course_ids'))
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        valid={str(x['id']) for x in c.execute('SELECT id FROM content WHERE kind="courses"')}
        if not selected <= valid: abort(400)
        c.executemany('INSERT OR IGNORE INTO enroll VALUES(?,?)',[(session['uid'],int(i)) for i in selected])
    flash('Kozi zimehifadhiwa.')
    return redirect(url_for('portal'))
@app.post('/enroll/<int:id>')
@auth()
def enroll(id):
    with db() as c:
        if not c.execute('SELECT 1 FROM content WHERE id=? AND kind="courses"',(id,)).fetchone():abort(404)
        c.execute('INSERT OR IGNORE INTO enroll VALUES(?,?)',(session['uid'],id))
    return redirect(url_for('portal'))
@app.route('/payments',methods=['GET','POST'])
@auth()
def payments():
    with db() as c:
        courses=c.execute('SELECT content.* FROM content JOIN enroll ON content.id=enroll.course WHERE enroll.member=?',(session['uid'],)).fetchall()
        if request.method=='POST':
            try:
                course=next(x for x in courses if x['id']==int(request.form['course']));amount=int(request.form['amount']);ref=request.form['reference'].strip()
                if amount!=10000 or not ref:raise ValueError()
                if c.execute('SELECT 1 FROM payments WHERE member=? AND course=? AND status IN ("Pending","Approved")',(session['uid'],course['id'])).fetchone():raise ValueError()
                c.execute('INSERT INTO payments(member,course,amount,reference) VALUES(?,?,?,?)',(session['uid'],course['id'],amount,ref));flash('Malipo yamewasilishwa kwa uhakiki.');return redirect(url_for('portal'))
            except (ValueError,StopIteration,sqlite3.IntegrityError):flash('Taarifa za malipo si sahihi au kumbukumbu imetumika.')
    return render_template('payments.html',courses=courses)
@app.route('/contact',methods=['GET','POST'])
def contact():
    if request.method=='POST':
        with db() as c:c.execute('INSERT INTO messages(name,phone,body) VALUES(?,?,?)',tuple(request.form[k] for k in ['name','phone','body']))
        flash('Ujumbe umepokelewa.');return redirect(url_for('contact'))
    return render_template('contact.html')
@app.route('/admin')
@auth(True)
def admin():
    with db() as c:
        members=c.execute('SELECT members.*, (SELECT group_concat(content.title) FROM enroll JOIN content ON content.id=enroll.course WHERE enroll.member=members.id) AS course_names FROM members WHERE role="member" ORDER BY id').fetchall();rows=c.execute('SELECT * FROM content ORDER BY id DESC').fetchall();payments=c.execute('SELECT payments.*,members.name,content.title FROM payments JOIN members ON members.id=payments.member JOIN content ON content.id=payments.course').fetchall();messages=c.execute('SELECT * FROM messages ORDER BY id DESC').fetchall()
    return render_template('admin.html',members=members,rows=rows,payments=payments,messages=messages)
@app.post('/admin/content')
@auth(True)
def content():
    f=request.form;kind=f['kind'];id=f.get('id');fee=10000 if kind=='courses' else 0
    if kind not in KINDS or fee<0:abort(400)
    material=f.get('material','').strip()
    if material and not material.startswith(('https://','http://')):abort(400)
    with db() as c:
        vals=(kind,f['title'],f['body'],fee,f.get('event_date'),material)
        if id:c.execute('UPDATE content SET kind=?,title=?,body=?,fee=?,event_date=?,material=? WHERE id=?',(*vals,id))
        else:c.execute('INSERT INTO content(kind,title,body,fee,event_date,material) VALUES(?,?,?,?,?,?)',vals)
    return redirect(url_for('admin'))
@app.post('/admin/delete/<int:id>')
@auth(True)
def delete(id):
    with db() as c:
        if c.execute('SELECT 1 FROM enroll WHERE course=?',(id,)).fetchone():flash('Kozi yenye wanachama haiwezi kufutwa.')
        else:c.execute('DELETE FROM content WHERE id=?',(id,))
    return redirect(url_for('admin'))
@app.post('/admin/payment/<int:id>')
@auth(True)
def verify(id):
    status=request.form['status']
    if status not in ['Approved','Rejected']:abort(400)
    with db() as c:c.execute('UPDATE payments SET status=? WHERE id=?',(status,id))
    return redirect(url_for('admin'))
@app.route('/admin/members.pdf')
@auth(True)
def pdf():
    from xml.sax.saxutils import escape
    from reportlab.platypus import Image
    with db() as c:members=c.execute('SELECT members.*, (SELECT group_concat(content.title) FROM enroll JOIN content ON content.id=enroll.course WHERE enroll.member=members.id) AS course_names FROM members WHERE role="member" ORDER BY id').fetchall()
    buf=io.BytesIO();styles=getSampleStyleSheet();doc=SimpleDocTemplate(buf,pagesize=landscape(A4),leftMargin=24,rightMargin=24);data=[['ID','Jina','Simu','Umri','Jinsia','Mkoa / Wilaya','Email','Usajili']]
    for u in members:data.append([Paragraph(escape(str(v or '')),styles['BodyText']) for v in [u['number'],u['name'],u['phone'],age(u['dob']),u['gender'],u['region']+' / '+u['district'],u['email'],u['joined']]])
    table=LongTable(data,colWidths=[115,110,95,35,55,120,140,75],repeatRows=1);table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#09254b')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#edf2f7')])]))
    doc.build([Image(os.path.join(app.static_folder,'logo.webp'),width=55,height=55),Paragraph('BVK | Youth Creative Minds - Members Register',styles['Title']),Paragraph(f'Confidential | {date.today()} | Total: {len(members)}',styles['Normal']),Spacer(1,15),table]);buf.seek(0);return send_file(buf,download_name='YCM-members.pdf',as_attachment=True,mimetype='application/pdf')
@app.post('/admin/member/<int:id>')
@auth(True)
def member_status(id):
    with db() as c:c.execute('UPDATE members SET active=? WHERE id=? AND role="member"',(int(request.form['active']=='1'),id))
    return redirect(url_for('admin'))
@app.route('/community',methods=['GET','POST'])
@auth()
def community():
    with db() as c:
        if request.method=='POST':
            body=request.form.get('body','').strip()
            if not 0<len(body)<=2000:abort(400)
            c.execute('INSERT INTO chat(member,body) VALUES(?,?)',(session['uid'],body));return redirect(url_for('community'))
        rows=c.execute('SELECT chat.*,members.name FROM chat JOIN members ON members.id=chat.member ORDER BY chat.id DESC LIMIT 100').fetchall()
    return render_template('community.html',rows=list(reversed(rows)))
@app.post('/admin/chat/<int:id>')
@auth(True)
def remove_chat(id):
    with db() as c:c.execute('DELETE FROM chat WHERE id=?',(id,))
    return redirect(url_for('community'))
@app.route('/feedback',methods=['GET','POST'])
@auth()
def feedback():
    with db() as c:
        if request.method=='POST':
            body=request.form.get('body','').strip()
            if session['role']=='admin' or not 0<len(body)<=4000:abort(400)
            c.execute('INSERT INTO feedback(member,body) VALUES(?,?)',(session['uid'],body));return redirect(url_for('feedback'))
        rows=c.execute('SELECT feedback.*,members.name FROM feedback JOIN members ON members.id=feedback.member WHERE ? OR member=? ORDER BY feedback.id DESC',(session['role']=='admin',session['uid'])).fetchall()
    return render_template('feedback.html',rows=rows)
@app.post('/admin/feedback/<int:id>')
@auth(True)
def reply(id):
    body=request.form.get('reply','').strip()
    if not 0<len(body)<=4000:abort(400)
    with db() as c:c.execute('UPDATE feedback SET reply=? WHERE id=?',(body,id))
    return redirect(url_for('feedback'))
@app.route('/attendance',methods=['GET','POST'])
@auth()
def attendance():
    admin_user=session['role']=='admin';day=request.values.get('day',date.today().isoformat())
    try:d=date.fromisoformat(day)
    except ValueError:abort(400)
    with db() as c:
        if request.method=='POST':
            if not admin_user:abort(403)
            if d.weekday() not in (5,6) or d>date.today():flash('Chagua Jumamosi au Jumapili iliyofika.');return redirect(url_for('attendance',day=day))
            for u in c.execute('SELECT id FROM members WHERE role="member" AND active=1 AND joined<=?',(day,)).fetchall():
                status=request.form.get('status_'+str(u['id']))
                if status in ('Present','Absent','Excused'):c.execute('INSERT INTO attendance VALUES(?,?,?) ON CONFLICT(member,day) DO UPDATE SET status=excluded.status',(u['id'],day,status))
            return redirect(url_for('attendance',day=day))
        members=c.execute('SELECT members.*,attendance.status FROM members LEFT JOIN attendance ON attendance.member=members.id AND attendance.day=? WHERE role="member" AND active=1 AND joined<=? ORDER BY name',(day,day)).fetchall() if admin_user else []
        rows=c.execute('SELECT attendance.*,members.name,members.number FROM attendance JOIN members ON members.id=attendance.member WHERE ? OR member=? ORDER BY day DESC,name',(admin_user,session['uid'])).fetchall()
    return render_template('attendance.html',members=members,rows=rows,day=day)
@app.get('/admin/course-payments')
@auth(True)
def course_payments():
    with db() as c:
        rows=c.execute("SELECT content.title,members.name,members.number,members.active,COALESCE(SUM(CASE WHEN payments.status='Approved' THEN payments.amount ELSE 0 END),0) AS paid,MAX(CASE WHEN payments.status='Pending' THEN 1 ELSE 0 END) AS pending FROM enroll JOIN members ON members.id=enroll.member JOIN content ON content.id=enroll.course LEFT JOIN payments ON payments.member=enroll.member AND payments.course=enroll.course GROUP BY enroll.member,enroll.course ORDER BY content.title,members.name").fetchall()
    return render_template('course_payments.html',rows=rows)
if __name__=='__main__':app.run()
