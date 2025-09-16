import threading
import time
import logging
from datetime import datetime, timedelta
from models import Robot, TaskExecution, Alert, RobotConnectionLog
from utils.robot_api import RobotAPIClient
from extensions import db
import json

logger = logging.getLogger(__name__)

class MonitoringService:
    """Real-time monitoring service for robot fleet"""
    
    def __init__(self, app, socketio):
        self.app = app
        self.socketio = socketio
        self.running = False
        self.threads = []
    
    def start(self):
        """Start all monitoring services"""
        self.running = True
        
        # Start robot health monitoring
        health_thread = threading.Thread(target=self._robot_health_monitor)
        health_thread.daemon = True
        health_thread.start()
        self.threads.append(health_thread)
        
        # Start task execution monitoring
        task_thread = threading.Thread(target=self._task_execution_monitor)
        task_thread.daemon = True
        task_thread.start()
        self.threads.append(task_thread)
        
        # Start system health monitoring
        system_thread = threading.Thread(target=self._system_health_monitor)
        system_thread.daemon = True
        system_thread.start()
        self.threads.append(system_thread)
        
        # Start alert monitoring
        alert_thread = threading.Thread(target=self._alert_monitor)
        alert_thread.daemon = True
        alert_thread.start()
        self.threads.append(alert_thread)
        
        logger.info("Monitoring services started")
    
    def stop(self):
        """Stop all monitoring services"""
        self.running = False
        logger.info("Monitoring services stopped")
    
    def _robot_health_monitor(self):
        """Monitor robot health and connectivity"""
        while self.running:
            try:
                with self.app.app_context():
                    robots = Robot.query.all()
                    
                    for robot in robots:
                        try:
                            client = RobotAPIClient(robot)
                            success, message = client.test_connection()
                            
                            old_status = robot.status
                            
                            if success:
                                robot.update_status('online')
                                
                                # Get detailed status
                                status_data = client.get_status()
                                if status_data:
                                    # Update robot position and battery
                                    if 'current_position' in status_data:
                                        pos = status_data['current_position']
                                        robot.update_position(
                                            pos.get('x', robot.current_position_x or 0),
                                            pos.get('y', robot.current_position_y or 0),
                                            pos.get('theta', robot.current_position_theta or 0),
                                            commit=False
                                        )
                                    
                                    if 'battery_level' in status_data:
                                        robot.battery_level = status_data['battery_level']
                                    
                                    if 'ros_connected' in status_data:
                                        robot.ros_connected = status_data['ros_connected']
                                
                            else:
                                robot.update_status('offline')
                                
                                # Create alert for offline robot
                                if old_status == 'online':
                                    self._create_alert(
                                        robot.id, 'warning',
                                        'Robot Offline',
                                        f'Robot {robot.name} has gone offline: {message}'
                                    )
                            
                            # Emit real-time update
                            self.socketio.emit('robot_status_update', {
                                'robot_id': robot.id,
                                'status': robot.status,
                                'last_seen': robot.last_seen.isoformat() if robot.last_seen else None,
                                'battery_level': robot.battery_level,
                                'position': {
                                    'x': robot.current_position_x,
                                    'y': robot.current_position_y,
                                    'theta': robot.current_position_theta
                                },
                                'ros_connected': robot.ros_connected
                            }, room='dashboard')
                            
                            # Emit to robot-specific room
                            self.socketio.emit('robot_update', {
                                'status': robot.status,
                                'last_seen': robot.last_seen.isoformat() if robot.last_seen else None,
                                'battery_level': robot.battery_level,
                                'position': {
                                    'x': robot.current_position_x,
                                    'y': robot.current_position_y,
                                    'theta': robot.current_position_theta
                                }
                            }, room=f'robot_{robot.id}')
                            
                        except Exception as e:
                            logger.error(f"Error monitoring robot {robot.name}: {e}")
                            robot.update_status('error')
                            
                            self._create_alert(
                                robot.id, 'error',
                                'Robot Monitoring Error',
                                f'Error monitoring robot {robot.name}: {str(e)}'
                            )
                    
                    db.session.commit()
                    
            except Exception as e:
                logger.error(f"Error in robot health monitor: {e}")
            
            time.sleep(30)  # Check every 30 seconds
    
    def _task_execution_monitor(self):
        """Monitor task execution progress"""
        while self.running:
            try:
                with self.app.app_context():
                    # Get running task executions
                    running_executions = TaskExecution.query.filter_by(status='running').all()
                    
                    for execution in running_executions:
                        try:
                            robot = execution.robot
                            client = RobotAPIClient(robot)
                            
                            # Get task status from robot
                            status_data = client.get_status()
                            
                            if status_data:
                                # Update execution progress
                                if 'progress' in status_data:
                                    execution.update_progress(
                                        status_data['progress'],
                                        status_data.get('current_step', execution.current_step),
                                        commit=False
                                    )
                                
                                # Check if task completed
                                if status_data.get('status') == 'completed':
                                    execution.mark_completed(status_data.get('result'))
                                elif status_data.get('status') == 'failed':
                                    execution.mark_failed(status_data.get('error', 'Task failed'))
                                
                                # Emit real-time update
                                self.socketio.emit('task_progress_update', {
                                    'execution_id': execution.id,
                                    'robot_id': robot.id,
                                    'progress': execution.progress_percentage,
                                    'current_step': execution.current_step,
                                    'status': execution.status
                                }, room='dashboard')
                                
                                self.socketio.emit('task_progress', {
                                    'execution_id': execution.id,
                                    'progress': execution.progress_percentage,
                                    'current_step': execution.current_step,
                                    'status': execution.status
                                }, room=f'robot_{robot.id}')
                        
                        except Exception as e:
                            logger.error(f"Error monitoring task execution {execution.id}: {e}")
                    
                    db.session.commit()
                    
            except Exception as e:
                logger.error(f"Error in task execution monitor: {e}")
            
            time.sleep(5)  # Check every 5 seconds
    
    def _system_health_monitor(self):
        """Monitor overall system health"""
        while self.running:
            try:
                with self.app.app_context():
                    # Calculate system metrics
                    total_robots = Robot.query.count()
                    online_robots = Robot.query.filter_by(status='online').count()
                    error_robots = Robot.query.filter_by(status='error').count()
                    
                    active_tasks = TaskExecution.query.filter(
                        TaskExecution.status.in_(['pending', 'running'])
                    ).count()
                    
                    unack_alerts = Alert.query.filter_by(acknowledged=False).count()
                    
                    # Calculate health score
                    health_score = 100
                    if total_robots > 0:
                        offline_ratio = (total_robots - online_robots) / total_robots
                        health_score -= offline_ratio * 30
                        
                        error_ratio = error_robots / total_robots
                        health_score -= error_ratio * 40
                    
                    if unack_alerts > 10:
                        health_score -= min(20, unack_alerts - 10)
                    
                    health_score = max(0, health_score)
                    
                    # Determine system status
                    if health_score >= 90:
                        system_status = 'healthy'
                    elif health_score >= 70:
                        system_status = 'warning'
                    else:
                        system_status = 'critical'
                    
                    # Emit system health update
                    self.socketio.emit('system_health_update', {
                        'health_score': health_score,
                        'system_status': system_status,
                        'metrics': {
                            'total_robots': total_robots,
                            'online_robots': online_robots,
                            'error_robots': error_robots,
                            'active_tasks': active_tasks,
                            'unack_alerts': unack_alerts
                        }
                    }, room='dashboard')
                    
            except Exception as e:
                logger.error(f"Error in system health monitor: {e}")
            
            time.sleep(60)  # Check every minute
    
    def _alert_monitor(self):
        """Monitor and emit new alerts"""
        last_check = datetime.utcnow()
        
        while self.running:
            try:
                with self.app.app_context():
                    # Get new alerts since last check
                    new_alerts = Alert.query.filter(
                        Alert.created_at > last_check
                    ).all()
                    
                    for alert in new_alerts:
                        # Emit new alert notification
                        self.socketio.emit('new_alert', {
                            'id': alert.id,
                            'level': alert.level,
                            'title': alert.title,
                            'message': alert.message,
                            'robot_id': alert.robot_id,
                            'robot_name': alert.robot.name if alert.robot else None,
                            'created_at': alert.created_at.isoformat()
                        }, room='dashboard')
                    
                    last_check = datetime.utcnow()
                    
            except Exception as e:
                logger.error(f"Error in alert monitor: {e}")
            
            time.sleep(10)  # Check every 10 seconds
    
    def _create_alert(self, robot_id, level, title, message):
        """Create a new alert"""
        try:
            alert = Alert(
                robot_id=robot_id,
                level=level,
                title=title,
                message=message
            )
            db.session.add(alert)
            db.session.commit()
            
            # Emit new alert immediately
            robot = Robot.query.get(robot_id) if robot_id else None
            self.socketio.emit('new_alert', {
                'id': alert.id,
                'level': level,
                'title': title,
                'message': message,
                'robot_id': robot_id,
                'robot_name': robot.name if robot else None,
                'created_at': alert.created_at.isoformat()
            }, room='dashboard')
            
        except Exception as e:
            logger.error(f"Error creating alert: {e}")

# Global monitoring service instance
monitoring_service = None

def start_monitoring_services(app, socketio):
    """Start all monitoring services"""
    global monitoring_service
    
    if monitoring_service is None:
        monitoring_service = MonitoringService(app, socketio)
        monitoring_service.start()
        logger.info("Real-time monitoring services initialized")

def stop_monitoring_services():
    """Stop all monitoring services"""
    global monitoring_service
    
    if monitoring_service:
        monitoring_service.stop()
        monitoring_service = None
        logger.info("Real-time monitoring services stopped")