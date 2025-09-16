from extensions import db
from models import User, Robot, Task, TaskExecution, Alert, RobotTaskTemplate, RobotConnectionLog
from werkzeug.security import generate_password_hash
import json
from datetime import datetime, timedelta

def init_database(app, db):
    """Initialize database with tables and default data"""
    with app.app_context():
        # Create all tables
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
            print("Created default admin user (admin/admin)")
        
        # Create sample tasks if none exist
        if Task.query.count() == 0:
            sample_tasks = [
                {
                    'name': 'Navigate to Goal',
                    'task_type': 'navigate',
                    'parameters': {'goalName': 'goal1'},
                    'estimated_duration': 120
                },
                {
                    'name': 'Dock Robot',
                    'task_type': 'dock',
                    'parameters': {'data': True},
                    'estimated_duration': 30
                },
                {
                    'name': 'Undock Robot',
                    'task_type': 'undock',
                    'parameters': {'data': True},
                    'estimated_duration': 30
                },
                {
                    'name': 'Rotate Robot',
                    'task_type': 'rotate',
                    'parameters': {'data': True},
                    'estimated_duration': 15
                },
                {
                    'name': 'Move Upside',
                    'task_type': 'upside',
                    'parameters': {'data': True},
                    'estimated_duration': 10
                },
                {
                    'name': 'Move Downside',
                    'task_type': 'downside',
                    'parameters': {'data': True},
                    'estimated_duration': 10
                }
            ]
            
            for task_data in sample_tasks:
                task = Task(
                    name=task_data['name'],
                    task_type=task_data['task_type'],
                    parameters=json.dumps(task_data['parameters']),
                    estimated_duration=task_data['estimated_duration']
                )
                db.session.add(task)
            
            print(f"Created {len(sample_tasks)} sample tasks")
        
        db.session.commit()
        print("Database initialization completed")

def create_sample_robot(app, db):
    """Create a sample robot for testing"""
    with app.app_context():
        sample_robot = Robot.query.filter_by(name='Sample Robot').first()
        if not sample_robot:
            sample_robot = Robot(
                name='Sample Robot',
                ip_address='192.168.1.100',
                port=2000,
                status='offline'
            )
            db.session.add(sample_robot)
            db.session.commit()
            print("Created sample robot")
            return sample_robot
        return sample_robot

def cleanup_old_data(app, db):
    """Clean up old logs and completed tasks"""
    with app.app_context():
        # Remove connection logs older than 30 days
        thirty_days_ago = datetime.utcnow() - timedelta(days=30)
        old_logs = RobotConnectionLog.query.filter(
            RobotConnectionLog.timestamp < thirty_days_ago
        ).delete()
        
        # Remove completed task executions older than 7 days
        seven_days_ago = datetime.utcnow() - timedelta(days=7)
        old_executions = TaskExecution.query.filter(
            TaskExecution.status == 'completed',
            TaskExecution.completed_at < seven_days_ago
        ).delete()
        
        # Remove acknowledged alerts older than 7 days
        old_alerts = Alert.query.filter(
            Alert.acknowledged == True,
            Alert.acknowledged_at < seven_days_ago
        ).delete()
        
        db.session.commit()
        print(f"Cleaned up {old_logs} old connection logs, {old_executions} old task executions, {old_alerts} old alerts")

def get_robot_statistics(app, db):
    """Get comprehensive robot statistics"""
    with app.app_context():
        stats = {
            'total_robots': Robot.query.count(),
            'online_robots': Robot.query.filter_by(status='online').count(),
            'offline_robots': Robot.query.filter_by(status='offline').count(),
            'busy_robots': Robot.query.filter_by(status='busy').count(),
            'error_robots': Robot.query.filter_by(status='error').count(),
            'total_tasks': Task.query.count(),
            'active_executions': TaskExecution.query.filter(
                TaskExecution.status.in_(['pending', 'running'])
            ).count(),
            'completed_today': TaskExecution.query.filter(
                TaskExecution.completed_at >= datetime.utcnow().date(),
                TaskExecution.status == 'completed'
            ).count(),
            'failed_today': TaskExecution.query.filter(
                TaskExecution.created_at >= datetime.utcnow().date(),
                TaskExecution.status == 'failed'
            ).count(),
            'unacknowledged_alerts': Alert.query.filter_by(acknowledged=False).count()
        }
        return stats

if __name__ == '__main__':
    from app import app
    init_database(app, db)
    create_sample_robot(app, db)