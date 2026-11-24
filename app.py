import os
import sqlite3
import uuid
from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = "campus_facility_secure_secret_key"

# 업로드 및 DB 설정
UPLOAD_FOLDER = os.path.join(app.root_path, 'static', 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 최대 5MB

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
DB_PATH = "facility.db"

# 관리자 계정 정보
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin1234!"

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def init_db():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id TEXT NOT NULL,
            building TEXT NOT NULL,
            room_detail TEXT NOT NULL,
            facility_type TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            image_filename TEXT,
            status TEXT DEFAULT '접수대기',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id TEXT NOT NULL,
            report_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            is_read INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (report_id) REFERENCES reports (id)
        )
    ''')
    conn.commit()
    conn.close()

# ==================== [공용 & 신고 라우트] ====================

@app.route('/')
def home():
    """메인 홈 화면 (home.html)"""
    conn = get_db()
    cursor = conn.cursor()

    stats = {'total': 0, 'waiting': 0, 'progress': 0, 'done': 0}
    cursor.execute("SELECT COUNT(*) FROM reports")
    stats['total'] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM reports WHERE status = '접수대기'")
    stats['waiting'] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM reports WHERE status = '보수진행중'")
    stats['progress'] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM reports WHERE status = '처리완료'")
    stats['done'] = cursor.fetchone()[0]

    cursor.execute("SELECT * FROM reports ORDER BY created_at DESC LIMIT 5")
    recent_reports = cursor.fetchall()
    conn.close()

    return render_template('home.html', stats=stats, recent_reports=recent_reports)

@app.route('/reports')
def index():
    """전체 신고 현황 목록 (index.html). home.html의 'list_reports'도 같은 화면을 가리킵니다."""
    building = request.args.get('building', '').strip()
    status = request.args.get('status', '').strip()
    keyword = request.args.get('keyword', '').strip()

    conn = get_db()
    cursor = conn.cursor()

    stats = {'total': 0, 'waiting': 0, 'progress': 0, 'done': 0}
    if session.get('is_admin'):
        cursor.execute("SELECT COUNT(*) FROM reports")
        stats['total'] = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM reports WHERE status = '접수대기'")
        stats['waiting'] = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM reports WHERE status = '보수진행중'")
        stats['progress'] = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM reports WHERE status = '처리완료'")
        stats['done'] = cursor.fetchone()[0]

    query = "SELECT * FROM reports WHERE 1=1"
    params = []

    if building:
        query += " AND building = ?"
        params.append(building)
    if status:
        query += " AND status = ?"
        params.append(status)
    if keyword:
        query += " AND (title LIKE ? OR description LIKE ? OR room_detail LIKE ?)"
        wildcard_kw = f"%{keyword}%"
        params.extend([wildcard_kw, wildcard_kw, wildcard_kw])

    query += " ORDER BY created_at DESC"
    cursor.execute(query, params)
    reports = cursor.fetchall()
    conn.close()

    return render_template('index.html', reports=reports, selected_building=building, selected_status=status, keyword=keyword, stats=stats)

@app.route('/report', methods=['GET', 'POST'])
def report_facility():
    if request.method == 'POST':
        student_id = request.form.get('student_id', '').strip()
        building = request.form.get('building', '').strip()
        room_detail = request.form.get('room_detail', '').strip()
        facility_type = request.form.get('facility_type', '').strip()
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()

        file = request.files.get('photo')
        image_filename = None

        if file and file.filename != '':
            if not allowed_file(file.filename):
                flash("이미지 파일(.jpg, .jpeg, .png)만 업로드할 수 있습니다.", "danger")
                return redirect(url_for('report_facility'))

            safe_name = secure_filename(file.filename)
            unique_filename = f"{uuid.uuid4().hex[:8]}_{safe_name}"
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
            file.save(file_path)
            image_filename = unique_filename

        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO reports (student_id, building, room_detail, facility_type, title, description, image_filename)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (student_id, building, room_detail, facility_type, title, description, image_filename))
        report_id = cursor.lastrowid

        init_msg = f"[{building} {room_detail}] '{title}' 신고가 정상 접수되었습니다."
        cursor.execute('''
            INSERT INTO notifications (student_id, report_id, message)
            VALUES (?, ?, ?)
        ''', (student_id, report_id, init_msg))

        conn.commit()
        conn.close()

        flash("시설 고장 신고가 접수되었습니다. '내 접수 내역'에서 진행 상황을 확인하실 수 있습니다.", "success")
        return redirect(url_for('my_reports', student_id=student_id))

    return render_template('report.html')

# ==================== [학생 본인 접수 내역 조회 및 취소] ====================

@app.route('/my_reports')
def my_reports():
    """학번 기반 내 고장 접수 내역 조회"""
    student_id = request.args.get('student_id', '').strip()
    reports = []
    
    if student_id:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT * FROM reports 
            WHERE student_id = ? 
            ORDER BY created_at DESC
        ''', (student_id,))
        reports = cursor.fetchall()
        conn.close()

    return render_template('my_reports.html', reports=reports, student_id=student_id)

@app.route('/cancel_report/<int:report_id>', methods=['POST'])
def cancel_report(report_id):
    """학생 본인: 접수대기 상태일 때만 신고 취소"""
    student_id = request.form.get('student_id', '').strip()
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM reports WHERE id = ? AND student_id = ?", (report_id, student_id))
    report = cursor.fetchone()

    if not report:
        flash("신고 내역을 찾을 수 없거나 취소 권한이 없습니다.", "danger")
    elif report['status'] != '접수대기':
        flash("이미 보수 진행 중이거나 완료된 건은 취소할 수 없습니다.", "danger")
    else:
        # 사진 파일 삭제
        if report['image_filename']:
            img_path = os.path.join(app.config['UPLOAD_FOLDER'], report['image_filename'])
            if os.path.exists(img_path):
                try:
                    os.remove(img_path)
                except Exception:
                    pass
        # 알림 및 신고 삭제
        cursor.execute("DELETE FROM notifications WHERE report_id = ?", (report_id,))
        cursor.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        conn.commit()
        flash("신고가 정상적으로 취소되었습니다.", "info")

    conn.close()
    return redirect(url_for('my_reports', student_id=student_id))

# ==================== [인앱 알림 라우트] ====================

@app.route('/notifications')
def my_notifications():
    student_id = request.args.get('student_id', '').strip()
    notifications = []
    unread_count = 0

    conn = get_db()
    cursor = conn.cursor()

    if student_id:
        cursor.execute('''
            SELECT * FROM notifications 
            WHERE student_id = ? 
            ORDER BY created_at DESC
        ''', (student_id,))
        notifications = cursor.fetchall()

        cursor.execute('''
            SELECT COUNT(*) FROM notifications 
            WHERE student_id = ? AND is_read = 0
        ''', (student_id,))
        unread_count = cursor.fetchone()[0]

    conn.close()
    return render_template('notifications.html', notifications=notifications, student_id=student_id, unread_count=unread_count)

@app.route('/notifications/read/<int:notif_id>', methods=['POST'])
def mark_as_read(notif_id):
    student_id = request.form.get('student_id', '')
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notif_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('my_notifications', student_id=student_id))

# ==================== [관리자 라우트] ====================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session['is_admin'] = True
            session['admin_user'] = username
            flash("시설 관리자 모드로 로그인되었습니다.", "info")
            return redirect(url_for('index'))
        else:
            flash("관리자 아이디 또는 비밀번호가 올바르지 않습니다.", "danger")

    return render_template('admin_login.html')

@app.route('/admin/logout')
def admin_logout():
    session.pop('is_admin', None)
    session.pop('admin_user', None)
    flash("관리자 모드에서 로그아웃되었습니다.", "info")
    return redirect(url_for('index'))

@app.route('/update_status/<int:report_id>', methods=['POST'])
def update_status(report_id):
    if not session.get('is_admin'):
        flash("상태 변경 권한이 없습니다. 관리자 로그인이 필요합니다.", "danger")
        return redirect(url_for('admin_login'))

    new_status = request.form.get('status')
    if new_status in ['접수대기', '보수진행중', '처리완료']:
        conn = get_db()
        cursor = conn.cursor()

        cursor.execute("SELECT student_id, title, status FROM reports WHERE id = ?", (report_id,))
        report = cursor.fetchone()

        if report:
            old_status = report['status']
            if old_status != new_status:
                cursor.execute("UPDATE reports SET status = ? WHERE id = ?", (new_status, report_id))
                msg = f"신고하신 [{report['title']}] 건의 상태가 '{old_status}' ➔ '{new_status}'(으)로 갱신되었습니다."
                cursor.execute('''
                    INSERT INTO notifications (student_id, report_id, message)
                    VALUES (?, ?, ?)
                ''', (report['student_id'], report_id, msg))
                conn.commit()
                flash(f"신고 건(No.{report_id}) 상태가 '{new_status}'(으)로 갱신되었습니다.", "success")
            else:
                flash(f"이미 '{new_status}' 상태입니다.", "info")

        conn.close()

    return redirect(url_for('index'))

@app.route('/admin/delete/<int:report_id>', methods=['POST'])
def delete_report(report_id):
    if not session.get('is_admin'):
        flash("신고 건을 삭제할 권한이 없습니다.", "danger")
        return redirect(url_for('admin_login'))

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT image_filename FROM reports WHERE id = ?", (report_id,))
    target = cursor.fetchone()
    if target and target['image_filename']:
        img_path = os.path.join(app.config['UPLOAD_FOLDER'], target['image_filename'])
        if os.path.exists(img_path):
            try:
                os.remove(img_path)
            except Exception:
                pass

    cursor.execute("DELETE FROM notifications WHERE report_id = ?", (report_id,))
    cursor.execute("DELETE FROM reports WHERE id = ?", (report_id,))
    conn.commit()
    conn.close()

    flash(f"신고 건(No.{report_id}) 및 연관 알림이 삭제되었습니다.", "info")
    return redirect(url_for('index'))

# home.html에서 사용하는 엔드포인트 별칭 (index와 동일한 전체 현황 목록 화면)
app.add_url_rule('/reports', endpoint='list_reports', view_func=index)

if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5003, use_reloader=False, threaded=False)