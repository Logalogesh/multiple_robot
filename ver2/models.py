from extensions import db
from datetime import datetime, timedelta
import json

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(120), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime)

    def to_dict(self):
        return {
            'id': self.id,
            'username': self.username,
            'is_admin': self.is_admin,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'last_login': self.last_login.isoformat() if self.last_login else None
        }

class Robot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    ip_address = db.Column(db.String(15), nullable=False)
    port = db.Column(db.Integer, nullable=False, default=2000)
    status = db.Column(db.String(20), default='offline')  # online, offline, busy, error
    last_seen = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Robot capabilities and info
    ros_connected = db.Column(db.Boolean, default=False)
    battery_level = db.Column(db.Float)
    current_position_x = db.Column(db.Float)
    current_position_y = db.Column(db.Float)
    current_position_theta = db.Column(db.Float)
    
    # Relationships
    task_executions = db.relationship('TaskExecution', back_populates='robot', lazy=True)
    alerts = db.relationship('Alert', back_populates='robot', lazy=True)
    available_tasks = db.relationship('RobotTaskTemplate', back_populates='robot', lazy=True)
    connection_logs = db.relationship('RobotConnectionLog', back_populates='robot', lazy=True)
    task_queue = db.relationship('TaskQueue', back_populates='robot', lazy=True)
    
    def __repr__(self):
        return f'<Robot {self.name}>'
    
    def get_base_url(self):
        return f"http://{self.ip_address}:{self.port}"
    
    def is_online(self):
        if not self.last_seen:
            return False
        return (datetime.utcnow() - self.last_seen).seconds < 60
    
    def update_status(self, status, commit=True):
        """Update robot status and last_seen timestamp"""
        self.status = status
        self.last_seen = datetime.utcnow()
        self.updated_at = datetime.utcnow()
        if commit:
            db.session.commit()
    
    def update_position(self, x, y, theta, commit=True):
        """Update robot position"""
        self.current_position_x = x
        self.current_position_y = y
        self.current_position_theta = theta
        self.updated_at = datetime.utcnow()
        if commit:
            db.session.commit()

class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    task_type = db.Column(db.String(50), nullable=False)  # navigate, dock, undock, rotate, etc.
    parameters = db.Column(db.Text)  # JSON string of task parameters
    estimated_duration = db.Column(db.Integer)  # seconds
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    executions = db.relationship('TaskExecution', back_populates='task', lazy=True)
    queue_items = db.relationship('TaskQueue', back_populates='task', lazy=True)
    
    def __repr__(self):
        return f'<Task {self.name}>'
    
    def get_parameters(self):
        if self.parameters:
            return json.loads(self.parameters)
        return {}
    
    def set_parameters(self, params_dict):
        """Set task parameters from dictionary"""
        self.parameters = json.dumps(params_dict) if params_dict else None

class TaskQueue(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    robot_id = db.Column(db.Integer, db.ForeignKey('robot.id'), nullable=False)
    task_id = db.Column(db.Integer, db.ForeignKey('task.id'), nullable=False)
    position = db.Column(db.Integer, nullable=False)
    loop_count = db.Column(db.Integer, default=1)
    delay_after = db.Column(db.Integer, default=0)  # seconds to wait after task completion
    status = db.Column(db.String(20), default='pending')  # pending, executing, completed, failed
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    robot = db.relationship('Robot', back_populates='task_queue', lazy=True)
    task = db.relationship('Task', back_populates='queue_items', lazy=True)

    def to_dict(self):
        return {
            'id': self.id,
            'robot_id': self.robot_id,
            'task_id': self.task_id,
            'position': self.position,
            'loop_count': self.loop_count,
            'delay_after': self.delay_after,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'robot': self.robot.to_dict() if self.robot else None,
            'task': self.task.to_dict() if self.task else None
        }

class TaskExecution(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    robot_id = db.Column(db.Integer, db.ForeignKey('robot.id'), nullable=False)
    task_id = db.Column(db.Integer, db.ForeignKey('task.id'), nullable=False)
    queue_item_id = db.Column(db.Integer, db.ForeignKey('task_queue.id'))
    
    status = db.Column(db.String(20), default='pending')  # pending, running, completed, failed, cancelled
    started_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    estimated_end_time = db.Column(db.DateTime)
    
    # Execution details
    progress_percentage = db.Column(db.Float, default=0.0)
    current_step = db.Column(db.String(200))
    error_message = db.Column(db.Text)
    result_data = db.Column(db.Text)  # JSON string of execution results
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    robot = db.relationship('Robot', back_populates='task_executions', lazy=True)
    task = db.relationship('Task', back_populates='executions', lazy=True)
    queue_item = db.relationship('TaskQueue', backref='executions', lazy=True)
    alerts = db.relationship('Alert', back_populates='task_execution', lazy=True)
    
    def __repr__(self):
        return f'<TaskExecution {self.id}>'
    
    def get_duration(self):
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        elif self.started_at:
            return (datetime.utcnow() - self.started_at).total_seconds()
        return 0
    
    def update_progress(self, percentage, step=None, commit=True):
        """Update task execution progress"""
        self.progress_percentage = percentage
        if step:
            self.current_step = step
        self.updated_at = datetime.utcnow()
        if commit:
            db.session.commit()
    
    def mark_started(self, estimated_duration=None, commit=True):
        """Mark task as started"""
        self.status = 'running'
        self.started_at = datetime.utcnow()
        if estimated_duration:
            self.estimated_end_time = datetime.utcnow() + timedelta(seconds=estimated_duration)
        self.updated_at = datetime.utcnow()
        if commit:
            db.session.commit()
    
    def mark_completed(self, result_data=None, commit=True):
        """Mark task as completed"""
        self.status = 'completed'
        self.completed_at = datetime.utcnow()
        self.progress_percentage = 100.0
        if result_data:
            self.result_data = json.dumps(result_data)
        self.updated_at = datetime.utcnow()
        if commit:
            db.session.commit()
    
    def mark_failed(self, error_message, commit=True):
        """Mark task as failed"""
        self.status = 'failed'
        self.completed_at = datetime.utcnow()
        self.error_message = error_message
        self.updated_at = datetime.utcnow()
        if commit:
            db.session.commit()

class Alert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    robot_id = db.Column(db.Integer, db.ForeignKey('robot.id'))
    task_execution_id = db.Column(db.Integer, db.ForeignKey('task_execution.id'))
    
    level = db.Column(db.String(20), nullable=False)  # info, warning, error, critical
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    acknowledged = db.Column(db.Boolean, default=False)
    acknowledged_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    acknowledged_at = db.Column(db.DateTime)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    robot = db.relationship('Robot', back_populates='alerts', lazy=True)
    task_execution = db.relationship('TaskExecution', back_populates='alerts', lazy=True)
    acknowledged_by_user = db.relationship('User', backref='acknowledged_alerts', lazy=True)
    
    def __repr__(self):
        return f'<Alert {self.title}>'
    
    def to_dict(self):
        return {
            'id': self.id,
            'robot_id': self.robot_id,
            'task_execution_id': self.task_execution_id,
            'level': self.level,
            'title': self.title,
            'message': self.message,
            'acknowledged': self.acknowledged,
            'acknowledged_by': self.acknowledged_by,
            'acknowledged_at': self.acknowledged_at.isoformat() if self.acknowledged_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'robot': self.robot.to_dict() if self.robot else None
        }
    
    def acknowledge(self, user_id, commit=True):
        """Acknowledge the alert"""
        self.acknowledged = True
        self.acknowledged_by = user_id
        self.acknowledged_at = datetime.utcnow()
        if commit:
            db.session.commit()

class RobotTaskTemplate(db.Model):
    """Store available tasks fetched from each robot"""
    id = db.Column(db.Integer, primary_key=True)
    robot_id = db.Column(db.Integer, db.ForeignKey('robot.id'), nullable=False)
    task_name = db.Column(db.String(100), nullable=False)
    task_type = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text)
    parameters_schema = db.Column(db.Text)  # JSON schema for task parameters
    estimated_duration = db.Column(db.Integer)  # seconds
    last_updated = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    robot = db.relationship('Robot', back_populates='available_tasks', lazy=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'robot_id': self.robot_id,
            'task_name': self.task_name,
            'task_type': self.task_type,
            'description': self.description,
            'parameters_schema': json.loads(self.parameters_schema) if self.parameters_schema else {},
            'estimated_duration': self.estimated_duration,
            'last_updated': self.last_updated.isoformat() if self.last_updated else None
        }

class RobotConnectionLog(db.Model):
    """Log robot connection events"""
    id = db.Column(db.Integer, primary_key=True)
    robot_id = db.Column(db.Integer, db.ForeignKey('robot.id'), nullable=False)
    event_type = db.Column(db.String(20), nullable=False)  # connected, disconnected, error
    message = db.Column(db.Text)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    robot = db.relationship('Robot', back_populates='connection_logs', lazy=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'robot_id': self.robot_id,
            'event_type': self.event_type,
            'message': self.message,
            'timestamp': self.timestamp.isoformat() if self.timestamp else None
        }