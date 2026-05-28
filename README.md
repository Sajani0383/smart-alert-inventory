# Smart Alert Inventory Management System

A full-stack inventory management web application built with Python, Flask, MySQL, HTML, CSS, and JavaScript. The system helps manage products, warehouses, suppliers, stock levels, purchase orders, users, and inventory transactions through a centralized dashboard.

## Features

- Product, category, warehouse, supplier, user, and stock management
- Purchase order and order detail tracking
- Inventory transaction monitoring
- Low stock and critical stock alerts
- Expiry tracking for stock items
- Dashboard with inventory metrics and recent activity
- Decision support module for:
  - Safety stock
  - Reorder point
  - EOQ (Economic Order Quantity)
  - Days of cover
  - Recommended replenishment quantity
- Search and filter support for management views

## Tech Stack

- Backend: Python, Flask
- Database: MySQL
- Frontend: HTML, CSS, JavaScript

## Project Structure

```text
inventory-app/
├── app.py
├── templates/
│   └── index.html
├── README.md
└── .gitignore
```

## Setup Instructions

1. Clone the repository:

```bash
git clone https://github.com/Sajani0383/smart-alert-inventory
cd smart-alert-inventory
```

2. Create and activate a virtual environment:

```bash
python -m venv .venv
.venv\Scripts\activate
```

3. Install dependencies:

```bash
pip install flask mysql-connector-python
```

4. Configure environment variables:

```powershell
$env:FLASK_SECRET_KEY="your-secret-key"
$env:DB_HOST="localhost"
$env:DB_USER="root"
$env:DB_PASSWORD="your-db-password"
$env:DB_NAME="smart_alert_inventory"
$env:DB_PORT="3306"
```

5. Run the application:

```bash
python app.py
```

## Note

Do not commit real database passwords or secret keys to GitHub. Use environment variables for local development and deployment.

## Resume Summary

Built a smart inventory management system using Flask and MySQL to manage stock, products, suppliers, warehouses, purchase orders, and transactions. Implemented real-time dashboard analytics, alert tracking, expiry monitoring, and decision-support features such as reorder point, safety stock, and EOQ calculations.
