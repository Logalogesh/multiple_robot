from flask import Blueprint, render_template, request, jsonify, flash, redirect, url_for
from routes.auth import login_required, admin_required
from models import Robot, RobotTaskTemplate, RobotConnectionLog, Alert
from utils.robot_api import RobotAPIClient, test_all_robots, sync_robot_tasks
from extensions import db
from datetime import datetime
import json

bp = Blueprint('robots', __name__, url_prefix='/robots')

@bp.route('/')
@bp.route('/list')
@login_required
def list():
    """List all robots with their status"""
    page = request.args.get('page', 1, type=int)
    per_page = 20
    
    robots = Robot.query.paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    return render_template('robots/list.html', robots=robots)

@bp.route('/add', methods=['GET', 'POST'])
@admin_required
def add():
    """Add a new robot"""
    if request.method == 'POST':
        name = request.form.get('name')
        ip_address = request.form.get('ip_address')
        port = request.form.get('port', 2000, type=int)
        
        if not name or not ip_address:
            flash('Name and IP address are required!', 'error')
            return render_template('robots/add.html')
        
        # Check if robot with same IP already exists
        existing = Robot.query.filter_by(ip_address=ip_address, port=port).first()
        if existing:
            flash('Robot with this IP and port already exists!', 'error')
            return render_template('robots/add.html')
        
        robot = Robot(
            name=name,
            ip_address=ip_address,
            port=port,
            status='offline'
        )
        
        db.session.add(robot)
        db.session.commit()
        
        # Test connection immediately
        client = RobotAPIClient(robot)
        success, message = client.test_connection()
        
        if success:
            flash(f'Robot "{name}" added successfully and is online!', 'success')
            # Sync tasks in background
            sync_robot_tasks(robot.id)
        else:
            flash(f'Robot "{name}" added but connection failed: {message}', 'warning')
        
        return redirect(url_for('robots.list'))
    
    return render_template('robots/add.html')

@bp.route('/<int:robot_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit(robot_id):
    """Edit robot configuration"""
    robot = Robot.query.get_or_404(robot_id)
    
    if request.method == 'POST':
        robot.name = request.form.get('name')
        robot.ip_address = request.form.get('ip_address')
        robot.port = request.form.get('port', type=int)
        
        db.session.commit()
        flash(f'Robot "{robot.name}" updated successfully!', 'success')
        return redirect(url_for('robots.list'))
    
    return render_template('robots/edit.html', robot=robot)

@bp.route('/<int:robot_id>/delete', methods=['POST'])
@admin_required
def delete(robot_id):
    """Delete a robot"""
    robot = Robot.query.get_or_404(robot_id)
    
    # Delete related records
    RobotTaskTemplate.query.filter_by(robot_id=robot_id).delete()
    RobotConnectionLog.query.filter_by(robot_id=robot_id).delete()
    
    db.session.delete(robot)
    db.session.commit()
    
    flash(f'Robot "{robot.name}" deleted successfully!', 'success')
    return redirect(url_for('robots.list'))

@bp.route('/<int:robot_id>')
@login_required
def detail(robot_id):
    """Show robot details"""
    robot = Robot.query.get_or_404(robot_id)
    
    # Get recent connection logs
    recent_logs = RobotConnectionLog.query.filter_by(robot_id=robot_id)\
        .order_by(RobotConnectionLog.timestamp.desc()).limit(10).all()
    
    # Get available tasks
    available_tasks = RobotTaskTemplate.query.filter_by(robot_id=robot_id).all()
    
    # Get recent alerts
    recent_alerts = Alert.query.filter_by(robot_id=robot_id)\
        .order_by(Alert.created_at.desc()).limit(5).all()
    
    return render_template('robots/detail.html', 
                         robot=robot,
                         recent_logs=recent_logs,
                         available_tasks=available_tasks,
                         recent_alerts=recent_alerts)

@bp.route('/api/<int:robot_id>/test_connection', methods=['POST'])
@login_required
def test_connection(robot_id):
    """Test connection to a specific robot"""
    robot = Robot.query.get_or_404(robot_id)
    
    client = RobotAPIClient(robot)
    success, message = client.test_connection()
    
    return jsonify({
        'success': success,
        'message': message,
        'status': robot.status,
        'last_seen': robot.last_seen.isoformat() if robot.last_seen else None
    })

@bp.route('/api/test_all_connections', methods=['POST'])
@login_required
def test_all_connections():
    """Test connection to all robots"""
    results = test_all_robots()
    return jsonify(results)

@bp.route('/api/<int:robot_id>/sync_tasks', methods=['POST'])
@login_required
def sync_tasks(robot_id):
    """Synchronize available tasks for a robot"""
    success, message = sync_robot_tasks(robot_id)
    
    if success:
        # Get updated task count
        task_count = RobotTaskTemplate.query.filter_by(robot_id=robot_id).count()
        return jsonify({
            'success': True,
            'message': message,
            'task_count': task_count
        })
    else:
        return jsonify({
            'success': False,
            'message': message
        }), 400

@bp.route('/api/<int:robot_id>/status', methods=['GET'])
@login_required
def get_status(robot_id):
    """Get current robot status"""
    robot = Robot.query.get_or_404(robot_id)
    
    client = RobotAPIClient(robot)
    status_data = client.get_status()
    
    if status_data:
        # Update robot position if available
        if 'current_position' in status_data:
            pos = status_data['current_position']
            robot.update_position(
                pos.get('x', 0),
                pos.get('y', 0),
                pos.get('theta', 0)
            )
        
        # Update battery level if available
        if 'battery_level' in status_data:
            robot.battery_level = status_data['battery_level']
            db.session.commit()
    
    return jsonify({
        'robot_id': robot.id,
        'name': robot.name,
        'status': robot.status,
        'last_seen': robot.last_seen.isoformat() if robot.last_seen else None,
        'battery_level': robot.battery_level,
        'position': {
            'x': robot.current_position_x,
            'y': robot.current_position_y,
            'theta': robot.current_position_theta
        },
        'ros_connected': robot.ros_connected,
        'api_status': status_data
    })

@bp.route('/api/<int:robot_id>/stop_task', methods=['POST'])
@login_required
def stop_task(robot_id):
    """Stop current task on robot"""
    robot = Robot.query.get_or_404(robot_id)
    
    client = RobotAPIClient(robot)
    success, message = client.stop_current_task()
    
    if success:
        robot.update_status('online')
        return jsonify({
            'success': True,
            'message': 'Task stopped successfully'
        })
    else:
        return jsonify({
            'success': False,
            'message': f'Failed to stop task: {message}'
        }), 400

@bp.route('/api/stats', methods=['GET'])
@login_required
def robot_stats():
    """Get robot statistics"""
    stats = {
        'total': Robot.query.count(),
        'online': Robot.query.filter_by(status='online').count(),
        'offline': Robot.query.filter_by(status='offline').count(),
        'busy': Robot.query.filter_by(status='busy').count(),
        'error': Robot.query.filter_by(status='error').count()
    }
    
    return jsonify(stats)

@bp.route('/monitor')
@login_required
def monitor():
    """Real-time robot monitoring page"""
    robots = Robot.query.all()
    return render_template('robots/monitor.html', robots=robots)