from flask import Flask, render_template, request, redirect, session, flash, url_for
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta, time
from flask_migrate import Migrate
from flask import Response
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
import io

app = Flask(__name__)
app.secret_key = "secret123"  # required for session

# Database setup
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///conferences.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)
migrate = Migrate(app, db)

# ----------------------------
# Database Models
# ----------------------------
class Conference(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)

class HR(db.Model):  # HOD users only
    __tablename__ = 'hr'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(100), nullable=False)

# Initialize DB with default HR
with app.app_context():
    db.create_all()
    if not HR.query.filter_by(username="hr1").first():
        hr1 = HR(username="hr1", password="hr@123")
        db.session.add(hr1)
        db.session.commit()

# ----------------------------
# Routes
# ----------------------------
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        uname = request.form['username']
        pwd = request.form['password']
        hr = HR.query.filter_by(username=uname, password=pwd).first()
        if hr:
            session['user'] = hr.username
            return redirect('/dashboard')
        else:
            return "Invalid username or password"
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/dashboard')
def dashboard():
    if 'user' not in session:
        return redirect('/login')
    return render_template('dashboard.html', user=session['user'])

# ----------------------------
# Add Conference (only HODs)
# ----------------------------
def is_conflict(date, start_time, end_time):
    existing = Conference.query.filter_by(date=date).all()
    for conf in existing:
        # overlap check
        if start_time < conf.end_time and end_time > conf.start_time:
            return True
    return False

@app.route('/add', methods=['GET', 'POST'])
def add_conference():
    if 'user' not in session:
        return redirect('/login')

    if request.method == 'POST':
        title = request.form['title']
        desc = request.form['description']
        date_str = request.form['date']
        start_time_str = request.form['start_time']
        end_time_str = request.form['end_time']

        date = datetime.strptime(date_str, "%Y-%m-%d").date()
        start_time = datetime.strptime(start_time_str, "%H:%M").time()
        end_time = datetime.strptime(end_time_str, "%H:%M").time()

        if is_conflict(date, start_time, end_time):
            flash("⚠️ This time slot clashes with another conference!", "danger")
            # Render the add page again, keeping the form values
            return render_template('add.html', title=title, description=desc,
                                   date=date_str, start_time=start_time_str, end_time=end_time_str)
        else:
            new_conf = Conference(
                title=title,
                description=desc,
                date=date,
                start_time=start_time,
                end_time=end_time
            )
            db.session.add(new_conf)
            db.session.commit()
            flash("✅ Conference added successfully!", "success")
            return redirect('/view')

    return render_template('add.html')

# ----------------------------
# View Conferences (everyone)
# ----------------------------
@app.route('/view')
def view_conferences():
    conferences = Conference.query.all()
    return render_template('view.html', conferences=conferences)

# ----------------------------
@app.route('/edit/<int:id>', methods=['GET', 'POST'])
def edit_conference(id):
    conf = Conference.query.get_or_404(id)

    if request.method == 'POST':
        new_date = datetime.strptime(request.form['date'], "%Y-%m-%d").date()
        new_start = datetime.strptime(request.form['start'][:5], "%H:%M").time()
        new_end = datetime.strptime(request.form['end'][:5], "%H:%M").time()
        new_title = request.form['title']
        new_desc = request.form['description']

        # Check for conflicts on the NEW date
        existing_confs = Conference.query.filter_by(date=new_date).filter(Conference.id != conf.id).all()
        overlap = any(new_start < c.end_time and new_end > c.start_time for c in existing_confs)

        if overlap:
            flash("⚠️ This time slot clashes with another conference!", "danger")
            return redirect(url_for('edit_conference', id=conf.id))   # ✅ redirect so flash works

        # No conflict → update
        conf.date = new_date
        conf.start_time = new_start
        conf.end_time = new_end
        conf.title = new_title
        conf.description = new_desc
        db.session.commit()

        flash('✅ Conference updated successfully!', 'success')
        return redirect(url_for('calendar_view'))

    return render_template('edit.html', conf=conf)



# ----------------------------
# Delete Conference (only HODs)
# ----------------------------
@app.route('/delete/<int:id>', methods=['POST'])
def delete_conference(id):
    if 'user' not in session:
        return redirect('/login')
    conf = Conference.query.get_or_404(id)
    db.session.delete(conf)
    db.session.commit()
    return redirect('/view')

# ----------------------------

# 15-Day Calendar View
@app.route('/calendar')
def calendar_view():
    conferences = Conference.query.all()

    today = datetime.today().date()
    days_15 = [today + timedelta(days=i) for i in range(15)]  # Next 15 days

    start_hour = 9
    end_hour = 17
    interval = 15  # minutes

    # Generate slots as datetime objects
    time_slots = []
    current = datetime.combine(today, time(start_hour, 0))
    end_time = datetime.combine(today, time(end_hour, 45))
    while current <= end_time:
        time_slots.append(current)
        current += timedelta(minutes=interval)

    # Build calendar data {day: {slot_str: conf or None}}
    calendar_data = {}
    for day in days_15:
        calendar_data[day] = {}
        for slot_dt in time_slots:
            slot_str = slot_dt.time().strftime('%H:%M')
            slot_time = slot_dt.time()

            # Check overlapping conferences
            conf = next(
                (
                    c for c in conferences
                    if c.date == day and c.start_time <= slot_time < (datetime.combine(datetime.today(), c.end_time) + timedelta(minutes=1)).time()
                ),
                None
            )

            calendar_data[day][slot_str] = conf

    return render_template(
        'calendar.html',
        calendar_data=calendar_data,
        week_days=days_15,  # 15 days instead of 7
        time_slots=[t.time().strftime('%H:%M') for t in time_slots]
    )

@app.route('/download_pdf')
def download_pdf():
    # Fetch data again (like in calendar_view)
    conferences = Conference.query.all()
    today = datetime.today()
    start_of_week = today - timedelta(days=today.weekday())
    week_days = [(start_of_week + timedelta(days=i)).date() for i in range(7)]

    start_hour, end_hour, interval = 9, 17, 15
    time_slots = []
    current = datetime.combine(datetime.today(), time(start_hour, 0))
    end_time = datetime.combine(datetime.today(), time(end_hour, 45))
    while current <= end_time:
        time_slots.append(current.time().strftime('%H:%M'))
        current += timedelta(minutes=interval)

    # Build calendar data
    calendar_data = {}
    for day in week_days:
        calendar_data[day] = {}
        for slot in time_slots:
            slot_time = datetime.strptime(slot, "%H:%M").time()
            conf = next(
                (c for c in conferences if c.date == day and c.start_time <= slot_time < c.end_time),
                None
            )
            calendar_data[day][slot] = conf

    # Create PDF in memory
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()

    # Table header
    data = [["Time / Day"] + [d.strftime("%a %d-%m-%Y") for d in week_days]]

    # Rows
    for slot in time_slots:
        row = [slot]
        for day in week_days:
            conf = calendar_data[day][slot]
            if conf:
                row.append(f"Reserved: {conf.title}")
            else:
                row.append("Available")
        data.append(row)

    # Create Table
    table = Table(data)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.grey),
        ("TEXTCOLOR", (0,0), (-1,0), colors.whitesmoke),
        ("ALIGN", (0,0), (-1,-1), "CENTER"),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 8),
        ("BOTTOMPADDING", (0,0), (-1,0), 6),
        ("BACKGROUND", (0,1), (-1,-1), colors.beige),
        ("GRID", (0,0), (-1,-1), 0.5, colors.black),
    ]))

    elements = [Paragraph("Weekly Conference Calendar", styles["Title"]), table]
    doc.build(elements)

    buffer.seek(0)
    return Response(buffer, mimetype="application/pdf",
                    headers={"Content-Disposition": "attachment;filename=weekly_calendar.pdf"})
if __name__ == '__main__':
    app.run()
