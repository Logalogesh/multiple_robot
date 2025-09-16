from flask import Blueprint, render_template, jsonify
from routes.auth import login_required
from models import Robot, TaskExecution, Alert
from datetime import datetime, timedelta
from extensions import db
bp = Blueprint('dashboard', __name__)

@bp.route('/dashboard')
@login_required
def index():
    # Get summary statistics
    total_robots = Robot.query.count()
    online_robots = Robot.query.filter(Robot.status == 'online').count()
    busy_robots = Robot.query.filter(Robot.status == 'busy').count()
    
    # Recent task executions
    recent_tasks = TaskExecution.query.order_by(TaskExecution.created_at.desc()).limit(10).all()
    
    # Unacknowledged alerts
    unack_alerts = Alert.query.filter_by(acknowledged=False).count()
    
    # Active task executions
    active_tasks = TaskExecution.query.filter(TaskExecution.status.in_(['pending', 'running'])).count()
    
    return render_template('dashboard/index.html', 
                         total_robots=total_robots,
                         online_robots=online_robots,
                         busy_robots=busy_robots,
                         recent_tasks=recent_tasks,
                         unack_alerts=unack_alerts,
                         active_tasks=active_tasks)

@bp.route('/api/dashboard/stats')
@login_required
def dashboard_stats():
    """API endpoint for real-time dashboard statistics"""
    stats = {
        'robots': {
            'total': Robot.query.count(),
            'online': Robot.query.filter(Robot.status == 'online').count(),
            'offline': Robot.query.filter(Robot.status == 'offline').count(),
            'busy': Robot.query.filter(Robot.status == 'busy').count(),
            'error': Robot.query.filter(Robot.status == 'error').count()
        },
        'tasks': {
            'active': TaskExecution.query.filter(TaskExecution.status.in_(['pending', 'running'])).count(),
            'completed_today': TaskExecution.query.filter(
                TaskExecution.completed_at >= datetime.utcnow().date()
            ).count(),
            'failed_today': TaskExecution.query.filter(
                TaskExecution.status == 'failed',
                TaskExecution.created_at >= datetime.utcnow().date()
            ).count()
        },
        'alerts': {
            'unacknowledged': Alert.query.filter_by(acknowledged=False).count(),
            'critical': Alert.query.filter_by(level='critical', acknowledged=False).count(),
            'warnings': Alert.query.filter_by(level='warning', acknowledged=False).count()
        }
    }
    
    return jsonify(stats)
