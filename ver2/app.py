from flask import Flask, render_template, request, jsonify, session, redirect, url_for, flash
from flask_socketio import SocketIO, emit, join_room, leave_room
from datetime import datetime, timedelta
import requests
import json
import threading
import time
from werkzeug.security import generate_password_hash, check_password_hash
import logging
from logging.handlers import RotatingFileHandler
import os

# Initialize Flask app
app = Flask(__name__)
app.config.from_object('config.Config')

# Initialize database from extensions
from extensions import db
db.init_app(app)

socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Configure logging
if not app.debug:
    if not os.path.exists('logs'):
        os.mkdir('logs')
    file_handler = RotatingFileHandler('logs/robot_fleet.log', maxBytes=10240, backupCount=10)
    file_handler.setFormatter(logging.Formatter(
        '%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
    ))
    file_handler.setLevel(logging.INFO)
    app.logger.addHandler(file_handler)
    app.logger.setLevel(logging.INFO)
    app.logger.info('Robot Fleet Manager startup')

# Import models after db initialization
from models import Robot, Task, TaskExecution, Alert, User

# Create tables and default admin user
with app.app_context():
    db.create_all()
    
    # Create default admin user if not exists
    admin = User.query.filter_by(username='admin').first()
    if not admin:
        admin = User(
            username='admin',
            password_hash=generate_password_hash('admin'),
            is_admin=True
        )
        db.session.add(admin)
        db.session.commit()

# Import routes after model initialization
from routes import auth, robots, tasks, dashboard

# Register blueprints
app.register_blueprint(auth.bp)
app.register_blueprint(robots.bp)
app.register_blueprint(tasks.bp)
app.register_blueprint(dashboard.bp)

from utils.monitoring import MonitoringService, start_monitoring_services
from utils.task_executor import start_cleanup_scheduler

@app.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    return redirect(url_for('dashboard.index'))

@app.errorhandler(404)
def not_found_error(error):
    return render_template('errors/404.html'), 404

@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return render_template('errors/500.html'), 500

@socketio.on('connect')
def handle_connect():
    if 'user_id' not in session:
        return False
    
    join_room('dashboard')
    emit('status', {'message': 'Connected to real-time updates'})
    app.logger.info(f'User {session.get("username")} connected to real-time updates')

@socketio.on('disconnect')
def handle_disconnect():
    if 'user_id' in session:
        leave_room('dashboard')
        app.logger.info(f'User {session.get("username")} disconnected from real-time updates')

@socketio.on('join_robot_room')
def handle_join_robot_room(data):
    if 'user_id' not in session:
        return False
    
    robot_id = data.get('robot_id')
    if robot_id:
        join_room(f'robot_{robot_id}')
        emit('status', {'message': f'Joined robot {robot_id} updates'})

@socketio.on('leave_robot_room')
def handle_leave_robot_room(data):
    if 'user_id' not in session:
        return False
    
    robot_id = data.get('robot_id')
    if robot_id:
        leave_room(f'robot_{robot_id}')
        emit('status', {'message': f'Left robot {robot_id} updates'})

@app.route('/alerts')
def alerts():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    
    page = request.args.get('page', 1, type=int)
    per_page = 50
    
    alerts = Alert.query.order_by(Alert.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    return render_template('alerts/list.html', alerts=alerts)

@app.route('/api/alerts/<int:alert_id>/acknowledge', methods=['POST'])
def acknowledge_alert(alert_id):
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'Not authenticated'}), 401
    
    alert = Alert.query.get_or_404(alert_id)
    alert.acknowledge(session['user_id'])
    
    # Emit real-time update
    socketio.emit('alert_acknowledged', {
        'alert_id': alert_id,
        'acknowledged_by': session['username']
    }, room='dashboard')
    
    return jsonify({'success': True, 'message': 'Alert acknowledged'})

@app.route('/api/alerts/acknowledge_all', methods=['POST'])
def acknowledge_all_alerts():
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'Not authenticated'}), 401
    
    unack_alerts = Alert.query.filter_by(acknowledged=False).all()
    count = len(unack_alerts)
    
    for alert in unack_alerts:
        alert.acknowledge(session['user_id'], commit=False)
    
    db.session.commit()
    
    # Emit real-time update
    socketio.emit('alerts_acknowledged', {
        'count': count,
        'acknowledged_by': session['username']
    }, room='dashboard')
    
    return jsonify({'success': True, 'message': f'Acknowledged {count} alerts'})

if __name__ == '__main__':
    from database import init_database, create_sample_robot
    init_database(app, db)
    create_sample_robot(app, db)
    start_monitoring_services(app, socketio)  # Updated to pass only app and socketio
    start_cleanup_scheduler()
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)