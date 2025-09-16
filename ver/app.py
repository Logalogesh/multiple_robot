from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from models import db, User, Robot, TaskExecution
import requests
from concurrent.futures import ThreadPoolExecutor
import threading
from datetime import datetime
import time
import json

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-here'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Initialize extensions
db.init_app(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# Thread pool for concurrent robot communication
executor = ThreadPoolExecutor(max_workers=10)

# In-memory storage for robot status (for monitoring)
robot_statuses = {}
status_lock = threading.Lock()

# Task list management - store per robot
robot_task_lists = {}
task_list_lock = threading.Lock()

def fetch_robot_task_list(robot_ip, robot_port):
    """Fetch task list from a specific robot's API"""
    try:
        # Fetch task list from robot's API
        response = requests.get(f'http://{robot_ip}:{robot_port}/task_list', timeout=5)
        if response.status_code == 200:
            data = response.json()
            if data.get('success') and 'tasks' in data:
                return data['tasks']
            elif 'tasks' in data:
                return data['tasks']
        return []
    except Exception as e:
        print(f"Error fetching task list from {robot_ip}:{robot_port}: {e}")
        return []

def fetch_all_robot_tasks():
    """Fetch task lists from all robots"""
    robots = Robot.query.all()
    
    with task_list_lock:
        for robot in robots:
            try:
                tasks = fetch_robot_task_list(robot.ip_address, robot.port)
                if tasks:
                    robot_task_lists[robot.id] = {
                        'robot_name': robot.name,
                        'tasks': tasks
                    }
                else:
                    # Fallback to default tasks if API fails
                    robot_task_lists[robot.id] = {
                        'robot_name': robot.name,
                        'tasks': [
                            "Navigation Task 1",
                            "Navigation Task 2", 
                            "Docking Operation",
                            "Undocking Operation",
                            "Mapping Task",
                            "Inspection Routine"
                        ]
                    }
            except Exception as e:
                print(f"Error processing robot {robot.name}: {e}")
                # Fallback to default tasks
                robot_task_lists[robot.id] = {
                    'robot_name': robot.name,
                    'tasks': [
                        "Navigation Task 1",
                        "Navigation Task 2", 
                        "Docking Operation",
                        "Undocking Operation",
                        "Mapping Task",
                        "Inspection Routine"
                    ]
                }

@app.before_request
def before_request():
    """Initialize database and fetch task lists before first request"""
    if not hasattr(app, 'db_initialized'):
        db.create_all()
        
        # Create default admin user if it doesn't exist
        if not User.query.filter_by(username='admin').first():
            admin = User(username='admin')
            admin.set_password('admin')
            db.session.add(admin)
            db.session.commit()
        
        # Fetch task lists from all robots
        fetch_all_robot_tasks()
        
        app.db_initialized = True

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

@app.route('/')
@login_required
def index():
    return redirect(url_for('dashboard'))

@app.route('/dashboard')
@login_required
def dashboard():
    """Dashboard with overview of robots and tasks"""
    robots = Robot.query.all()
    
    # Get status for all robots
    robot_status_data = []
    with status_lock:
        for robot in robots:
            status_info = robot_statuses.get(robot.ip_address, {
                'status': 'idle',
                'task': 'None',
                'last_update': datetime.now().isoformat()
            })
            
            robot_status_data.append({
                'robot': robot,
                'status': status_info['status'],
                'current_task': status_info['task'],
                'last_update': status_info['last_update']
            })
    
    # Get recent task executions
    recent_executions = TaskExecution.query.join(Robot).order_by(
        TaskExecution.executed_at.desc()).limit(5).all()
    
    return render_template('dashboard.html', 
                         robots=robot_status_data,
                         recent_executions=recent_executions)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        user = User.query.filter_by(username=username).first()
        
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username or password', 'error')
    
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out successfully', 'success')
    return redirect(url_for('login'))

@app.route('/add_robot', methods=['GET', 'POST'])
@login_required
def add_robot():
    robots = Robot.query.all()
    
    if request.method == 'POST':
        name = request.form.get('name')
        ip_address = request.form.get('ip_address')
        port = request.form.get('port')
        
        # Basic validation
        if not all([name, ip_address, port]):
            flash('All fields are required', 'error')
            return render_template('add_robot.html', robots=robots)
        
        try:
            port = int(port)
            if port < 1 or port > 65535:
                flash('Port must be between 1 and 65535', 'error')
                return render_template('add_robot.html', robots=robots)
        except ValueError:
            flash('Port must be a valid number', 'error')
            return render_template('add_robot.html', robots=robots)
        
        # Check if robot with same IP already exists
        existing_robot = Robot.query.filter_by(ip_address=ip_address).first()
        if existing_robot:
            flash('A robot with this IP address already exists', 'error')
            return render_template('add_robot.html', robots=robots)
        
        # Create new robot
        robot = Robot(name=name, ip_address=ip_address, port=port)
        db.session.add(robot)
        db.session.commit()
        
        # Fetch tasks for the new robot
        try:
            tasks = fetch_robot_task_list(ip_address, port)
            with task_list_lock:
                robot_task_lists[robot.id] = {
                    'robot_name': name,
                    'tasks': tasks if tasks else [
                        "Navigation Task 1",
                        "Navigation Task 2", 
                        "Docking Operation",
                        "Undocking Operation",
                        "Mapping Task",
                        "Inspection Routine"
                    ]
                }
        except Exception as e:
            print(f"Error fetching tasks for new robot: {e}")
            with task_list_lock:
                robot_task_lists[robot.id] = {
                    'robot_name': name,
                    'tasks': [
                        "Navigation Task 1",
                        "Navigation Task 2", 
                        "Docking Operation",
                        "Undocking Operation",
                        "Mapping Task",
                        "Inspection Routine"
                    ]
                }
        
        flash(f'Robot "{name}" added successfully', 'success')
        return redirect(url_for('add_robot'))
    
    return render_template('add_robot.html', robots=robots)

@app.route('/add_task', methods=['GET', 'POST'])
@login_required
def add_task():
    robots = Robot.query.all()
    
    if request.method == 'POST':
        robot_id = request.form.get('robot_id')
        # task_name = request.form.get('task_name')
        
        # Get ordered tasks (from hidden inputs we add on submit)
        task_names = request.form.getlist('ordered_task_names')

        if not robot_id or not task_name:
            flash('Please select a robot and enter a task name', 'error')
            return render_template('add_task.html', robots=robots)
        
        robot = Robot.query.get(robot_id)
        if not robot:
            flash('Selected robot not found', 'error')
            return render_template('add_task.html', robots=robots)
        
        with task_list_lock:
            if robot.id not in robot_task_lists:
                robot_task_lists[robot.id] = {
                    'robot_name': robot.name,
                    'tasks': []
                }
            
            if task_name not in robot_task_lists[robot.id]['tasks']:
                robot_task_lists[robot.id]['tasks'].append(task_name)
                flash(f'Task "{task_name}" added to {robot.name} successfully', 'success')
            else:
                flash('Task already exists for this robot', 'warning')
        
        return redirect(url_for('add_task'))
    
    return render_template('add_task.html', robots=robots)

@app.route('/assign_tasks', methods=['GET', 'POST'])
@login_required
def assign_tasks():
    robots = Robot.query.all()
    
    if request.method == 'POST':
        robot_id = request.form.get('robot_id')
        task_names = request.form.getlist('task_names')  # Get multiple tasks
        
        if not robot_id or not task_names:
            flash('Please select both a robot and at least one task', 'error')
            return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)
        
        robot = Robot.query.get(robot_id)
        if not robot:
            flash('Selected robot not found', 'error')
            return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)
        
        # Create task execution records for each task
        execution_ids = []
        for task_name in task_names:
            execution = TaskExecution(robot_id=robot.id, task_name=task_name, status='pending')
            db.session.add(execution)
            db.session.flush()  # Get the ID without committing
            execution_ids.append((task_name, execution.id))
        
        db.session.commit()
        
        # Send tasks to robot in background
        def send_tasks_to_robot(robot_ip, robot_port, tasks, exec_ids):
            try:
                url = f"http://{robot_ip}:{robot_port}/api/execute_two_tasks"
                payload = {"taskNames": tasks}
                
                # Update status to running for all tasks
                with app.app_context():
                    for task_name, exec_id in exec_ids:
                        execution = TaskExecution.query.get(exec_id)
                        execution.status = 'running'
                    db.session.commit()
                
                # Update monitoring status
                with status_lock:
                    robot_statuses[robot_ip] = {
                        'status': 'running',
                        'task': ', '.join(tasks),
                        'last_update': datetime.now().isoformat()
                    }
                
                # Send request to robot
                response = requests.post(url, json=payload)
                
                # Update status based on response
                with app.app_context():
                    status = 'completed' if response.status_code == 200 else 'failed'
                    for task_name, exec_id in exec_ids:
                        execution = TaskExecution.query.get(exec_id)
                        execution.status = status
                        execution.completed_at = datetime.utcnow()
                    db.session.commit()
                
                # Update monitoring status
                with status_lock:
                    robot_statuses[robot_ip] = {
                        'status': status,
                        'task': ', '.join(tasks),
                        'last_update': datetime.now().isoformat()
                    }
                
            except Exception as e:
                # Handle any errors
                with app.app_context():
                    for task_name, exec_id in exec_ids:
                        execution = TaskExecution.query.get(exec_id)
                        execution.status = 'failed'
                        execution.completed_at = datetime.utcnow()
                    db.session.commit()
                
                # Update monitoring status
                with status_lock:
                    robot_statuses[robot_ip] = {
                        'status': 'failed',
                        'task': ', '.join(tasks),
                        'last_update': datetime.now().isoformat(),
                        'error': str(e)
                    }
        
        # Submit tasks to thread pool
        task_names_list = list(task_names)
        executor.submit(send_tasks_to_robot, robot.ip_address, robot.port, task_names_list, execution_ids)
        
        flash(f'{len(task_names)} tasks assigned to {robot.name} successfully', 'success')
        return redirect(url_for('assign_tasks'))
    
    return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)

@app.route('/monitor')
@login_required
def monitor():
    # Get all robots
    robots = Robot.query.all()
    
    # Prepare monitoring data
    monitoring_data = []
    with status_lock:
        for robot in robots:
            status_info = robot_statuses.get(robot.ip_address, {
                'status': 'idle',
                'task': 'None',
                'last_update': datetime.now().isoformat()
            })
            
            monitoring_data.append({
                'robot': robot,
                'status': status_info['status'],
                'current_task': status_info['task'],
                'last_update': status_info['last_update'],
                'error': status_info.get('error', '')
            })
    
    return render_template('monitor.html', monitoring_data=monitoring_data)

@app.route('/history')
@login_required
def history():
    page = request.args.get('page', 1, type=int)
    per_page = 20
    
    # Get all task executions with robot info
    executions = TaskExecution.query.join(Robot).order_by(TaskExecution.executed_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False)
    
    return render_template('history.html', executions=executions)

@app.route('/api/robot_tasks/<int:robot_id>', methods=['GET'])
@login_required
def api_robot_tasks(robot_id):
    """Fetch task list for a specific robot dynamically"""
    robot = Robot.query.get(robot_id)
    if not robot:
        return jsonify({"success": False, "message": "Robot not found"}), 404
    
    # Always fetch fresh tasks from robot
    tasks = fetch_robot_task_list(robot.ip_address, robot.port)

    if not tasks:  # fallback to stored or default tasks
        with task_list_lock:
            tasks = robot_task_lists.get(robot.id, {}).get("tasks", [
                "Navigation Task 1",
                "Navigation Task 2", 
                "Docking Operation",
                "Undocking Operation",
                "Mapping Task",
                "Inspection Routine"
            ])
    
    return jsonify({"success": True, "tasks": tasks})


@app.route('/api/robot_status')
@login_required
def api_robot_status():
    """API endpoint for getting current robot statuses (for AJAX updates)"""
    robots = Robot.query.all()
    
    status_data = {}
    with status_lock:
        for robot in robots:
            status_info = robot_statuses.get(robot.ip_address, {
                'status': 'idle',
                'task': 'None',
                'last_update': datetime.now().isoformat()
            })
            
            status_data[robot.id] = {
                'name': robot.name,
                'ip': robot.ip_address,
                'status': status_info['status'],
                'task': status_info['task'],
                'last_update': status_info['last_update'],
                'error': status_info.get('error', '')
            }
    
    return jsonify(status_data)

@app.route('/api/refresh_tasks', methods=['POST'])
@login_required
def api_refresh_tasks():
    """API endpoint to refresh task lists from all robots"""
    fetch_all_robot_tasks()
    with task_list_lock:
        return jsonify({"success": True, "message": "Task lists refreshed successfully"})

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)