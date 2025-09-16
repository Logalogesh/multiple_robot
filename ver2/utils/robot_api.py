import requests
import json
from datetime import datetime
from models import Robot, RobotConnectionLog, Alert
from extensions import db
import logging

logger = logging.getLogger(__name__)

class RobotAPIClient:
    """Client for communicating with robot APIs"""
    
    def __init__(self, robot):
        self.robot = robot
        self.base_url = robot.get_base_url()
        self.timeout = 30
    
    def _make_request(self, method, endpoint, data=None, params=None):
        """Make HTTP request to robot API"""
        url = f"{self.base_url}{endpoint}"
        
        try:
            if method.upper() == 'GET':
                response = requests.get(url, params=params, timeout=self.timeout)
            elif method.upper() == 'POST':
                response = requests.post(url, json=data, timeout=self.timeout)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")
            
            response.raise_for_status()
            return response.json() if response.content else {}
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Robot API request failed for {self.robot.name}: {e}")
            self._log_connection_event('error', str(e))
            raise
    
    def _log_connection_event(self, event_type, message):
        """Log connection events"""
        log_entry = RobotConnectionLog(
            robot_id=self.robot.id,
            event_type=event_type,
            message=message
        )
        db.session.add(log_entry)
        db.session.commit()
    
    def test_connection(self):
        """Test if robot is reachable"""
        try:
            response = self._make_request('GET', '/robot_pose')
            self.robot.update_status('online')
            self._log_connection_event('connected', 'Robot is online')
            return True, "Connection successful"
        except Exception as e:
            self.robot.update_status('offline')
            self._log_connection_event('disconnected', f'Connection failed: {e}')
            return False, str(e)
    
    def get_available_tasks(self):
        """Fetch available tasks from robot"""
        try:
            # This would depend on the robot's API structure
            # Based on the original code, we can infer some endpoints
            tasks = []
            
            # Check if robot has navigation capabilities
            try:
                nav_response = self._make_request('GET', '/task_list')
                if nav_response:
                    tasks.append({
                        'name': 'Navigate to Goal',
                        'type': 'navigate',
                        'description': 'Navigate robot to a predefined goal',
                        'parameters_schema': {
                            'goalName': {'type': 'string', 'required': True}
                        }
                    })
            except:
                pass
            
            # Add standard robot tasks
            standard_tasks = [
                {
                    'name': 'Dock Robot',
                    'type': 'dock',
                    'description': 'Dock the robot at charging station',
                    'parameters_schema': {}
                },
                {
                    'name': 'Undock Robot',
                    'type': 'undock',
                    'description': 'Undock the robot from charging station',
                    'parameters_schema': {}
                },
                {
                    'name': 'Rotate Robot',
                    'type': 'rotate',
                    'description': 'Rotate the robot in place',
                    'parameters_schema': {}
                },
                {
                    'name': 'Move Upside',
                    'type': 'upside',
                    'description': 'Move robot mechanism upside',
                    'parameters_schema': {}
                },
                {
                    'name': 'Move Downside',
                    'type': 'downside',
                    'description': 'Move robot mechanism downside',
                    'parameters_schema': {}
                }
            ]
            
            tasks.extend(standard_tasks)
            return tasks
            
        except Exception as e:
            logger.error(f"Failed to fetch tasks from {self.robot.name}: {e}")
            return []
    
    def execute_task(self, task_type, parameters=None):
        """Execute a task on the robot"""
        try:
            endpoint_map = {
                'navigate': '/navigate_to_goal',
                'dock': '/api/dock',
                'undock': '/api/undock',
                'rotate': '/api/rotate',
                'upside': '/api/upside',
                'downside': '/api/downside'
            }
            
            endpoint = endpoint_map.get(task_type)
            if not endpoint:
                raise ValueError(f"Unknown task type: {task_type}")
            
            response = self._make_request('POST', endpoint, data=parameters or {})
            return True, response
            
        except Exception as e:
            logger.error(f"Task execution failed on {self.robot.name}: {e}")
            return False, str(e)
    
    def get_status(self):
        """Get current robot status"""
        try:
            response = self._make_request('GET', '/api/task_status')
            return response
        except Exception as e:
            logger.error(f"Failed to get status from {self.robot.name}: {e}")
            return None
    
    def stop_current_task(self):
        """Stop currently executing task"""
        try:
            response = self._make_request('POST', '/stop_sequence')
            return True, response
        except Exception as e:
            logger.error(f"Failed to stop task on {self.robot.name}: {e}")
            return False, str(e)

def test_all_robots():
    """Test connection to all robots"""
    robots = Robot.query.all()
    results = []
    
    for robot in robots:
        client = RobotAPIClient(robot)
        success, message = client.test_connection()
        results.append({
            'robot': robot.to_dict(),
            'success': success,
            'message': message
        })
    
    return results

def sync_robot_tasks(robot_id):
    """Synchronize available tasks for a specific robot"""
    from models import RobotTaskTemplate
    
    robot = Robot.query.get(robot_id)
    if not robot:
        return False, "Robot not found"
    
    client = RobotAPIClient(robot)
    
    try:
        # Test connection first
        success, message = client.test_connection()
        if not success:
            return False, f"Connection failed: {message}"
        
        # Fetch available tasks
        tasks = client.get_available_tasks()
        
        # Clear existing task templates for this robot
        RobotTaskTemplate.query.filter_by(robot_id=robot_id).delete()
        
        # Add new task templates
        for task_data in tasks:
            template = RobotTaskTemplate(
                robot_id=robot_id,
                task_name=task_data['name'],
                task_type=task_data['type'],
                description=task_data.get('description', ''),
                parameters_schema=json.dumps(task_data.get('parameters_schema', {})),
                estimated_duration=task_data.get('estimated_duration', 60)
            )
            db.session.add(template)
        
        db.session.commit()
        return True, f"Synchronized {len(tasks)} tasks"
        
    except Exception as e:
        logger.error(f"Failed to sync tasks for robot {robot.name}: {e}")
        return False, str(e)