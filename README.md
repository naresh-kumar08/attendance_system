# Face Recognition Attendance Management System

<div align="center">

<h1> FACE RECOGNITION ATTENDANCE SYSTEM </h1>

<p>
  <b>Smart • Secure • Automated Attendance Management</b>
</p>

<p>
  A Python-based web application that automates employee attendance using real-time facial recognition technology.
</p>
<p>Live link:- <a href="https://attendance-system-chi-dun.vercel.app" target="main">https://attendance-system-chi-dun.vercel.app</a>/</p>
<img src="https://img.shields.io/badge/Python-3.x-blue?logo=python" />
<img src="https://img.shields.io/badge/OpenCV-Face%20Recognition-green?logo=opencv" />
<img src="https://img.shields.io/badge/Status-Active-success" />
<img src="https://img.shields.io/badge/Project-Full%20Stack-orange" />

</div>

---

## 📌 About The Project

The **Face Recognition Attendance Management System** is a web-based application developed to automate the traditional employee attendance process.

The application uses facial recognition technology to identify employees and automatically record their attendance. It provides separate dashboards for administrators and employees to manage and monitor attendance efficiently.

The system reduces manual work, minimizes attendance errors, and provides a centralized platform for employee attendance management.

---

## 🚀 Features

<table>
<tr>
<td width="50%">

<h3>👨‍💼 Admin Dashboard</h3>

- Secure Admin Login
- Employee Management
- Add / Update / Delete Employees
- Register Employee Face Data
- View All Attendance Records
- Edit Attendance Records
- Attendance Reports
- Employee Statistics

</td>
<td width="50%">

<h3>👨‍💻 Employee Dashboard</h3>

- Secure Employee Login
- Face Recognition Attendance
- View Personal Attendance
- Attendance History
- Daily Attendance Status
- Profile Information

</td>
</tr>
</table>

### 🎯 Face Recognition Features

- Real-time face detection.
- Automatic employee identification.
- Camera-based attendance marking.
- Automatic date and time recording.
- Duplicate attendance prevention.

---

## 🛠️ Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend Development |
| Django / Flask | Web Framework (as implemented) |
| HTML5 | Website Structure |
| CSS3 | Website Styling |
| JavaScript | Frontend Functionality |
| Bootstrap | Responsive UI |
| OpenCV | Face Detection |
| Face Recognition | Facial Identification |
| SQLite / PostgreSQL | Database Management |

---

## 🔄 How It Works

<div align="center">

<h3>Attendance Workflow</h3>

</div>

1. **Admin Login:** Administrator logs into the system.
2. **Employee Registration:** Admin adds employee details.
3. **Face Registration:** Employee facial data is captured and stored.
4. **Face Detection:** Employee opens the attendance page and camera captures their face.
5. **Face Matching:** System compares the captured face with registered facial data.
6. **Attendance Marking:** If the face matches, attendance is automatically recorded.
7. **Attendance Management:** Admin can view, manage, and generate attendance reports.

---

## 👥 User Roles & Permissions

| Functionality | Admin | Employee |
|---|:---:|:---:|
| Login | ✅ | ✅ |
| Add Employees | ✅ | ❌ |
| Manage Employees | ✅ | ❌ |
| Register Face Data | ✅ | ❌ |
| Mark Attendance | Management | Face Recognition |
| View Attendance | All Employees | Own Records |
| Edit Attendance | ✅ | ❌ |
| Generate Reports | ✅ | ❌ |

---

## 🔐 Demo Login Credentials

### Admin Account

| Field | Credentials |
|---|---|
| Username | `nareshseervi` |
| Password | `Naresh@123` |
| Role | Administrator |

### Employee Account

| Field | Credentials |
|---|---|
| Employee ID | `emp-2026-0007` |
| Password | `naresh@123` |
| Role | Employee |

> ⚠️ **Security Notice:** These credentials are for local development/testing only. Never publish real account passwords in a public repository. Change demo passwords before deployment.

---

## ⚙️ Installation & Setup

### Step 1: Clone Repository

```bash
git clone <your-repository-url>
```

### Step 2: Navigate to Project

```bash
cd face-recognition-attendance
```

### Step 3: Create Virtual Environment

```bash
python -m venv venv
```

### Step 4: Activate Environment

**Windows**

```bash
venv\Scripts\activate
```

### Step 5: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 6: Database Migration (Django)

```bash
python manage.py migrate
```

### Step 7: Run Application

```bash
python manage.py runserver
```

### Step 8: Open in Browser

```text
http://127.0.0.1:8000/
```

---

## 📁 Project Structure

```text
face-recognition-attendance/
│
├── manage.py
├── requirements.txt
│
├── templates/
│   ├── login.html
│   ├── admin_dashboard.html
│   └── employee_dashboard.html
│
├── static/
│   ├── css/
│   ├── js/
│   └── images/
│
├── employees/
│   ├── models.py
│   ├── views.py
│   └── urls.py
│
├── attendance/
│   ├── models.py
│   ├── views.py
│   └── urls.py
│
└── README.md
```

*Note: Update this structure according to your actual project files.*

---

## 🔮 Future Enhancements

- Email notifications for attendance.
- Monthly and yearly attendance reports.
- Export reports in Excel and PDF.
- Attendance analytics and charts.
- Advanced face anti-spoofing.
- Multiple camera support.

---

## 🎯 Project Objectives

- Automate employee attendance tracking.
- Reduce manual attendance errors.
- Improve attendance management efficiency.
- Provide centralized employee management.
- Save time using facial recognition technology.

---

<div align="center">

## 👨‍💻 Project Information

**Project Name:** Face Recognition Attendance Management System

**Domain:** Python Development | Computer Vision | Web Development

**Project Type:** Full-Stack Web Application

---

<p><b>Built with Python and Face Recognition Technology ❤️</b></p>

</div>
