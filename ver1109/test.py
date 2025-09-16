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
                # else:
                #     # Fallback to default tasks if API fails
                #     robot_task_lists[robot.id] = {
                #         'robot_name': robot.name,
                #         'tasks': [
                #             "Navigation Task 1",
                #             "Navigation Task 2", 
                #             "Docking Operation",
                #             "Undocking Operation",
                #             "Mapping Task",
                #             "Inspection Routine"
                #         ]
                #     }
            except Exception as e:
                print(f"Error processing robot {robot.name}: {e}")
                # Fallback to default tasks
                # robot_task_lists[robot.id] = {
                #     'robot_name': robot.name,
                #     'tasks': [
                #         "Navigation Task 1",
                #         "Navigation Task 2", 
                #         "Docking Operation",
                #         "Undocking Operation",
                #         "Mapping Task",
                #         "Inspection Routine"
                #     ]
                # }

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
    for robot in robots:
        # Get real-time status from robot_pose
        pose_status = get_robot_pose_status(robot.ip_address, robot.port)
        
        # Use the status from robot_pose for connection status
        if not pose_status.get("connected", False):
            status = "inactive"
            current_task = "Not connected"
        else:
            # Check internal status for running/completed/failed tasks
            with status_lock:
                internal_status = robot_statuses.get(robot.ip_address, {})
            
            # Priority: internal status (running/completed/failed) over pose status
            if internal_status.get('status') in ['running', 'completed', 'failed']:
                status = internal_status['status']
                current_task = internal_status.get('task', 'None')
            else:
                status = pose_status.get("status", "idle")
                current_task = "None"
        
        # Get last update time from internal status
        with status_lock:
            status_info = robot_statuses.get(robot.ip_address, {
                'last_update': datetime.now().isoformat()
            })
            
        robot_status_data.append({
            'robot': robot,
            'status': status,
            'current_task': current_task,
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
                        # "Navigation Task 1",
                        # "Navigation Task 2", 
                        # "Docking Operation",
                        # "Undocking Operation",
                        # "Mapping Task",
                        # "Inspection Routine"
                    ]
                }
        except Exception as e:
            print(f"Error fetching tasks for new robot: {e}")
            with task_list_lock:
                robot_task_lists[robot.id] = {
                    'robot_name': name,
                    'tasks': [
                        # "Navigation Task 1",
                        # "Navigation Task 2", 
                        # "Docking Operation",
                        # "Undocking Operation",
                        # "Mapping Task",
                        # "Inspection Routine"
                    ]
                }
        
        flash(f'Robot "{name}" added successfully', 'success')
        return redirect(url_for('add_robot'))
    
    return render_template('add_robot.html', robots=robots)


@app.route('/edit_robot/<int:robot_id>', methods=['POST'])
@login_required
def edit_robot(robot_id):
    """API endpoint to edit a robot"""
    robot = Robot.query.get_or_404(robot_id)
    
    name = request.form.get('name')
    ip_address = request.form.get('ip_address')
    port = request.form.get('port')
    
    # Basic validation
    if not all([name, ip_address, port]):
        flash('All fields are required', 'error')
        return redirect(url_for('robots'))
    
    try:
        port = int(port)
        if port < 1 or port > 65535:
            flash('Port must be between 1 and 65535', 'error')
            return redirect(url_for('robots'))
    except ValueError:
        flash('Port must be a valid number', 'error')
        return redirect(url_for('robots'))
    
    # Check if another robot with same IP already exists
    existing_robot = Robot.query.filter(
        Robot.ip_address == ip_address, 
        Robot.id != robot_id
    ).first()
    if existing_robot:
        flash('Another robot with this IP address already exists', 'error')
        return redirect(url_for('robots'))
    
    # Update robot
    robot.name = name
    robot.ip_address = ip_address
    robot.port = port
    db.session.commit()
    
    # Refresh tasks for the robot
    try:
        tasks = fetch_robot_task_list(ip_address, port)
        with task_list_lock:
            if tasks:
                robot_task_lists[robot_id] = {
                    'robot_name': name,
                    'tasks': tasks
                }
    except Exception as e:
        print(f"Error refreshing tasks for robot: {e}")
    
    flash(f'Robot "{name}" updated successfully', 'success')
    return redirect(url_for('add_robot'))


@app.route('/delete_robot/<int:robot_id>', methods=['POST'])
@login_required
def delete_robot(robot_id):
    """API endpoint to delete a robot"""
    robot = Robot.query.get_or_404(robot_id)

    # Check if robot is currently running or active tasks
    pose_status = get_robot_pose_status(robot.ip_address, robot.port)
    if pose_status.get("status") in ["running", "active"]:
        flash(f'Cannot delete {robot.name} while it is running or active tasks', 'error')
        return redirect(url_for('add_robot'))

    # Remove from task lists
    with task_list_lock:
        if robot_id in robot_task_lists:
            del robot_task_lists[robot_id]

    TaskExecution.query.filter_by(robot_id=robot.id).delete()

    db.session.delete(robot)
    db.session.commit()

    flash(f'Robot \"{robot.name}\" deleted successfully', 'success')
    return redirect(url_for('add_robot'))

@app.route('/add_task', methods=['GET', 'POST'])
@login_required
def add_task():
    robots = Robot.query.all()
    
    if request.method == 'POST':
        robot_id = request.form.get('robot_id')
        task_name = request.form.get('task_name')
        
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
            
            # Allow duplicate tasks by appending a unique identifier
            # Count how many times this task already exists
            count = sum(1 for t in robot_task_lists[robot.id]['tasks'] if t.startswith(task_name))
            if count > 0:
                new_task_name = f"{task_name} ({count+1})"
            else:
                new_task_name = task_name
                
            robot_task_lists[robot.id]['tasks'].append(new_task_name)
            flash(f'Task "{new_task_name}" added to {robot.name} successfully', 'success')
        
        return redirect(url_for('add_task'))
    
    return render_template('add_task.html', robots=robots)

@app.route('/assign_tasks', methods=['GET', 'POST'])
@login_required
def assign_tasks():
    robots = Robot.query.all()
    
    if request.method == 'POST':
        robot_id = request.form.get('robot_id')
        task_names = request.form.getlist('task_names')  # Get multiple tasks
        loop_count = int(request.form.get('loop_count', 1))
        maintain_order = 'maintain_order' in request.form
        
        if not robot_id or not task_names:
            flash('Please select both a robot and at least one task', 'error')
            return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)
        
        robot = Robot.query.get(robot_id)
        if not robot:
            flash('Selected robot not found', 'error')
            return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)

        # Check if robot is already running tasks (from our internal status)
        with status_lock:
            current_status = robot_statuses.get(robot.ip_address, {}).get('status', 'idle')
            if current_status == 'running':
                flash(f'Cannot assign tasks to {robot.name}. Robot is currently running tasks.', 'error')
                return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)

        pose_status = get_robot_pose_status(robot.ip_address, robot.port)
        # print("pose_status", pose_status)
        if not pose_status.get("connected", False):
            flash(f"Cannot assign tasks to {robot.name}. Robot is not connected.", "error")
            return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)

        if pose_status.get("status") not in ["idle", "completed"]:
            flash(f"Cannot assign tasks to {robot.name}. Robot is currently {pose_status.get('status')}.", "error")
            return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)
        
        # Apply looping
        if loop_count > 1:
            original_tasks = task_names.copy()
            for i in range(1, loop_count):
                if maintain_order:
                    task_names.extend(original_tasks)  # Keep the same order
                else:
                    task_names.extend(original_tasks)  # You could shuffle here if needed
        
        # Create task execution records for each task
        execution_ids = []
        for task_name in task_names:
            execution = TaskExecution(robot_id=robot.id, task_name=task_name, status='pending')
            db.session.add(execution)
            db.session.flush()  # Get the ID without committing
            execution_ids.append((task_name, execution.id))
        
        db.session.commit()
        
        def send_tasks_to_robot(robot_ip, robot_port, tasks, exec_ids):
            try:
                task_name_list = [name for name, _ in exec_ids]
                execution_id_list = [exec_id for _, exec_id in exec_ids]

                # Update status to running for all tasks
                with app.app_context():
                    for exec_id in execution_id_list:
                        execution = TaskExecution.query.get(exec_id)
                        execution.status = 'running'
                    db.session.commit()

                # Update monitoring status
                with status_lock:
                    robot_statuses[robot_ip] = {
                        'status': 'running',
                        'task': f'Sending {len(task_name_list)} tasks as a batch',
                        'last_update': datetime.now().isoformat()
                    }

                # Send all tasks in one batch request
                url = f"http://{robot_ip}:{robot_port}/api/execute_two_tasks"
                payload = {"taskNames": task_name_list}
                response = requests.post(url, json=payload)  # adjust timeout as needed

                with app.app_context():
                    for exec_id in execution_id_list:
                        execution = TaskExecution.query.get(exec_id)
                        if response.status_code == 200:
                            execution.status = 'completed'
                        else:
                            execution.status = 'failed'
                        execution.completed_at = datetime.utcnow()
                    db.session.commit()
                with status_lock:
                    robot_statuses[robot_ip] = {
                        'status': 'completed' if response.status_code == 200 else 'failed',
                        'task': f'Completed {len(task_name_list)} tasks',
                        'last_update': datetime.now().isoformat()
                    }

            except Exception as e:
                # Handle any general errors
                with app.app_context():
                    for exec_id in execution_id_list:
                        execution = TaskExecution.query.get(exec_id)
                        execution.status = 'failed'
                        execution.completed_at = datetime.utcnow()
                    db.session.commit()

                # Update monitoring status
                with status_lock:
                    robot_statuses[robot_ip] = {
                        'status': 'failed',
                        'task': f'Failed to send tasks',
                        'last_update': datetime.now().isoformat(),
                        'error': str(e)
                    }

        # Submit tasks to thread pool
        executor.submit(send_tasks_to_robot, robot.ip_address, robot.port, task_names, execution_ids)
        
        flash(f'{len(task_names)} tasks assigned to {robot.name} successfully', 'success')
        return redirect(url_for('assign_tasks'))
    
    return render_template('assign_tasks.html', robots=robots, robot_task_lists=robot_task_lists)


import socket

def check_ros_connection(robot_ip, port=9090, timeout=2):
    """Check if we can connect to the robot's ROSBridge (port 9090)."""
    try:
        with socket.create_connection((robot_ip, port), timeout=timeout):
            return True
    except Exception:
        return False

def get_robot_pose_status(robot_ip, robot_port, ros_port=9090):
    """
    Check robot connection status:
    - First check ROS connection on port 9090
    - Then call external /robot_pose endpoint (on robot_port, e.g. 5000)
    """

    ros_connected = check_ros_connection(robot_ip, ros_port)
    print(ros_connected)
    if not ros_connected:
        return {"connected": False, "status": "disconnected"}

    try:
        url = f"http://{robot_ip}:{robot_port}/map_data"
        resp = requests.get(url, timeout=2)
        if resp.status_code == 200:
            data = resp.json()
            # print(data)
            if data:  # if poseData exists
                return {
                    "connected": True,
                    "status": data.get("status", "idle"),  # use status field if available
                    "pose": data
                }
            else:
                return {"connected": True, "status": "idle"}  # fallback
        else:
            return {"connected": False, "status": "disconnected"}
    except Exception as e:
        return {"connected": False, "status": "disconnected", "error": str(e)}

@app.route('/monitor')
@login_required
def monitor():
    # Get all robots
    robots = Robot.query.all()
    
    # Prepare monitoring data
    monitoring_data = []
    for robot in robots:
        # Get real-time status from robot_pose
        pose_status = get_robot_pose_status(robot.ip_address, robot.port)
        
        # Use the status from robot_pose for connection status
        if not pose_status.get("connected", False):
            status = "inactive"
            current_task = "Not connected"
        else:
            # Check internal status for running/completed/failed tasks
            with status_lock:
                internal_status = robot_statuses.get(robot.ip_address, {})
            
            # Priority: internal status (running/completed/failed) over pose status
            if internal_status.get('status') in ['running', 'completed', 'failed']:
                status = internal_status['status']
                current_task = internal_status.get('task', 'None')
            else:
                status = pose_status.get("status", "idle")
                current_task = "None"
        
        # Get last update time from internal status
        with status_lock:
            status_info = robot_statuses.get(robot.ip_address, {
                'last_update': datetime.now().isoformat(),
                'error': ''
            })
            
        monitoring_data.append({
            'robot': robot,
            'status': status,
            'current_task': current_task,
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
                # "Navigation Task 1",
                # "Navigation Task 2", 
                # "Docking Operation",
                # "Undocking Operation",
                # "Mapping Task",
                # "Inspection Routine"
            ])
    
    return jsonify({"success": True, "tasks": tasks})

@app.route('/api/robot_status')
@login_required
def api_robot_status():
    """API endpoint for getting current robot statuses (for AJAX updates)"""
    robots = Robot.query.all()
    
    status_data = {}
    for robot in robots:
        # Get real-time status from robot_pose
        pose_status = get_robot_pose_status(robot.ip_address, robot.port)
        
        # Use the status from robot_pose for connection status
        if not pose_status.get("connected", False):
            status = "inactive"
            current_task = "Not connected"
        else:
            # Check internal status for running/completed/failed tasks
            with status_lock:
                internal_status = robot_statuses.get(robot.ip_address, {})
            
            # Priority: internal status (running/completed/failed) over pose status
            if internal_status.get('status') in ['running', 'completed', 'failed']:
                status = internal_status['status']
                current_task = internal_status.get('task', 'None')
            else:
                status = pose_status.get("status", "idle")
                current_task = "None"
        
        # Get last update time from internal status
        with status_lock:
            status_info = robot_statuses.get(robot.ip_address, {
                'last_update': datetime.now().isoformat(),
                'error': ''
            })
            
        status_data[robot.id] = {
            'name': robot.name,
            'ip': robot.ip_address,
            'status': status,
            'task': current_task,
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