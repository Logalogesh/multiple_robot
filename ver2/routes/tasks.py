from flask import Blueprint, render_template, request, jsonify, flash, redirect, url_for
from routes.auth import login_required, admin_required
from models import Robot, Task, TaskQueue, TaskExecution, RobotTaskTemplate, Alert
from utils.robot_api import RobotAPIClient
from utils.task_executor import TaskExecutor
from extensions import db
from datetime import datetime, timedelta
import json
import threading

bp = Blueprint('tasks', __name__, url_prefix='/tasks')

# Global task executor instance
task_executor = TaskExecutor()

@bp.route('/')
@bp.route('/list')
@login_required
def list():
    """List all tasks and executions"""
    page = request.args.get('page', 1, type=int)
    per_page = 50
    
    # Get recent task executions
    executions = TaskExecution.query.order_by(TaskExecution.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    # Get active queues
    active_queues = TaskQueue.query.filter_by(status='pending').order_by(TaskQueue.position).all()
    
    return render_template('tasks/list.html', executions=executions, active_queues=active_queues)

@bp.route('/queue/<int:robot_id>')
@login_required
def queue(robot_id):
    """Manage task queue for a specific robot"""
    robot = Robot.query.get_or_404(robot_id)
    
    # Get available tasks for this robot
    available_tasks = RobotTaskTemplate.query.filter_by(robot_id=robot_id).all()
    
    # Get current queue
    current_queue = TaskQueue.query.filter_by(robot_id=robot_id, status='pending')\
        .order_by(TaskQueue.position).all()
    
    # Get recent executions for this robot
    recent_executions = TaskExecution.query.filter_by(robot_id=robot_id)\
        .order_by(TaskExecution.created_at.desc()).limit(10).all()
    
    return render_template('tasks/queue.html', 
                         robot=robot,
                         available_tasks=available_tasks,
                         current_queue=current_queue,
                         recent_executions=recent_executions)

@bp.route('/api/<int:robot_id>/add_to_queue', methods=['POST'])
@login_required
def add_to_queue(robot_id):
    """Add a task to robot's queue"""
    data = request.get_json()
    
    task_template_id = data.get('task_template_id')
    loop_count = data.get('loop_count', 1)
    delay_after = data.get('delay_after', 0)
    parameters = data.get('parameters', {})
    
    if not task_template_id:
        return jsonify({'success': False, 'message': 'Task template ID required'}), 400
    
    # Get task template
    task_template = RobotTaskTemplate.query.get(task_template_id)
    if not task_template or task_template.robot_id != robot_id:
        return jsonify({'success': False, 'message': 'Invalid task template'}), 400
    
    # Create or get task
    task = Task.query.filter_by(
        name=task_template.task_name,
        task_type=task_template.task_type
    ).first()
    
    if not task:
        task = Task(
            name=task_template.task_name,
            task_type=task_template.task_type,
            parameters=json.dumps(parameters),
            estimated_duration=task_template.estimated_duration
        )
        db.session.add(task)
        db.session.flush()
    
    # Get next position in queue
    max_position = db.session.query(db.func.max(TaskQueue.position))\
        .filter_by(robot_id=robot_id, status='pending').scalar() or 0
    
    # Add to queue
    queue_item = TaskQueue(
        robot_id=robot_id,
        task_id=task.id,
        position=max_position + 1,
        loop_count=max(1, loop_count),
        delay_after=max(0, delay_after),
        status='pending'
    )
    
    db.session.add(queue_item)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': f'Task "{task.name}" added to queue',
        'queue_item': queue_item.to_dict()
    })

@bp.route('/api/<int:robot_id>/remove_from_queue/<int:queue_id>', methods=['DELETE'])
@login_required
def remove_from_queue(robot_id, queue_id):
    """Remove a task from robot's queue"""
    queue_item = TaskQueue.query.filter_by(
        id=queue_id, 
        robot_id=robot_id, 
        status='pending'
    ).first_or_404()
    
    position = queue_item.position
    
    # Remove the item
    db.session.delete(queue_item)
    
    # Reorder remaining items
    TaskQueue.query.filter(
        TaskQueue.robot_id == robot_id,
        TaskQueue.status == 'pending',
        TaskQueue.position > position
    ).update({TaskQueue.position: TaskQueue.position - 1})
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': 'Task removed from queue'
    })

@bp.route('/api/<int:robot_id>/reorder_queue', methods=['POST'])
@login_required
def reorder_queue(robot_id):
    """Reorder tasks in robot's queue"""
    data = request.get_json()
    queue_order = data.get('queue_order', [])
    
    if not queue_order:
        return jsonify({'success': False, 'message': 'Queue order required'}), 400
    
    # Update positions
    for i, queue_id in enumerate(queue_order):
        TaskQueue.query.filter_by(
            id=queue_id,
            robot_id=robot_id,
            status='pending'
        ).update({TaskQueue.position: i + 1})
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': 'Queue reordered successfully'
    })

@bp.route('/api/<int:robot_id>/start_queue', methods=['POST'])
@login_required
def start_queue(robot_id):
    """Start executing tasks in robot's queue"""
    robot = Robot.query.get_or_404(robot_id)
    
    # Check if robot is available
    if robot.status not in ['online', 'offline']:
        return jsonify({
            'success': False,
            'message': f'Robot is {robot.status}, cannot start queue'
        }), 400
    
    # Check if there are pending tasks
    pending_tasks = TaskQueue.query.filter_by(
        robot_id=robot_id,
        status='pending'
    ).count()
    
    if pending_tasks == 0:
        return jsonify({
            'success': False,
            'message': 'No pending tasks in queue'
        }), 400
    
    # Start task execution in background
    thread = threading.Thread(
        target=task_executor.execute_robot_queue,
        args=(robot_id,)
    )
    thread.daemon = True
    thread.start()
    
    return jsonify({
        'success': True,
        'message': f'Started executing {pending_tasks} tasks for {robot.name}'
    })

@bp.route('/api/<int:robot_id>/stop_queue', methods=['POST'])
@login_required
def stop_queue(robot_id):
    """Stop executing tasks in robot's queue"""
    robot = Robot.query.get_or_404(robot_id)
    
    # Stop current execution
    success = task_executor.stop_robot_execution(robot_id)
    
    if success:
        return jsonify({
            'success': True,
            'message': f'Stopped task execution for {robot.name}'
        })
    else:
        return jsonify({
            'success': False,
            'message': 'No active execution to stop'
        }), 400

@bp.route('/api/<int:robot_id>/clear_queue', methods=['POST'])
@login_required
def clear_queue(robot_id):
    """Clear all pending tasks from robot's queue"""
    deleted_count = TaskQueue.query.filter_by(
        robot_id=robot_id,
        status='pending'
    ).delete()
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': f'Cleared {deleted_count} tasks from queue'
    })

@bp.route('/api/execution/<int:execution_id>/status')
@login_required
def execution_status(execution_id):
    """Get detailed status of a task execution"""
    execution = TaskExecution.query.get_or_404(execution_id)
    
    status_data = {
        'id': execution.id,
        'status': execution.status,
        'progress_percentage': execution.progress_percentage,
        'current_step': execution.current_step,
        'started_at': execution.started_at.isoformat() if execution.started_at else None,
        'estimated_end_time': execution.estimated_end_time.isoformat() if execution.estimated_end_time else None,
        'error_message': execution.error_message,
        'duration': execution.get_duration(),
        'robot': {
            'id': execution.robot.id,
            'name': execution.robot.name,
            'status': execution.robot.status
        },
        'task': {
            'id': execution.task.id,
            'name': execution.task.name,
            'type': execution.task.task_type
        }
    }
    
    # Add remaining time if execution is running
    if execution.status == 'running' and execution.estimated_end_time:
        remaining_seconds = (execution.estimated_end_time - datetime.utcnow()).total_seconds()
        status_data['remaining_time'] = max(0, remaining_seconds)
    
    return jsonify(status_data)

@bp.route('/api/<int:robot_id>/queue_status')
@login_required
def queue_status(robot_id):
    """Get current queue status for a robot"""
    robot = Robot.query.get_or_404(robot_id)
    
    # Get queue items
    queue_items = TaskQueue.query.filter_by(robot_id=robot_id)\
        .order_by(TaskQueue.position).all()
    
    # Get current execution
    current_execution = TaskExecution.query.filter_by(
        robot_id=robot_id,
        status='running'
    ).first()
    
    queue_data = []
    for item in queue_items:
        queue_data.append({
            'id': item.id,
            'position': item.position,
            'status': item.status,
            'loop_count': item.loop_count,
            'delay_after': item.delay_after,
            'task': {
                'name': item.task.name,
                'type': item.task.task_type,
                'estimated_duration': item.task.estimated_duration
            }
        })
    
    return jsonify({
        'robot': {
            'id': robot.id,
            'name': robot.name,
            'status': robot.status
        },
        'queue': queue_data,
        'current_execution': {
            'id': current_execution.id,
            'progress': current_execution.progress_percentage,
            'current_step': current_execution.current_step
        } if current_execution else None,
        'is_executing': task_executor.is_robot_executing(robot_id)
    })

@bp.route('/monitor')
@login_required
def monitor():
    """Real-time task execution monitoring"""
    robots = Robot.query.all()
    
    # Get active executions
    active_executions = TaskExecution.query.filter(
        TaskExecution.status.in_(['pending', 'running'])
    ).all()
    
    return render_template('tasks/monitor.html', 
                         robots=robots,
                         active_executions=active_executions)

@bp.route('/api/stats')
@login_required
def task_stats():
    """Get task execution statistics"""
    today = datetime.utcnow().date()
    
    stats = {
        'active_executions': TaskExecution.query.filter(
            TaskExecution.status.in_(['pending', 'running'])
        ).count(),
        'completed_today': TaskExecution.query.filter(
            TaskExecution.status == 'completed',
            TaskExecution.completed_at >= today
        ).count(),
        'failed_today': TaskExecution.query.filter(
            TaskExecution.status == 'failed',
            TaskExecution.created_at >= today
        ).count(),
        'total_pending': TaskQueue.query.filter_by(status='pending').count(),
        'robots_executing': len(task_executor.get_executing_robots())
    }
    
    return jsonify(stats)