import threading
import time
import logging
from datetime import datetime, timedelta
from models import Robot, TaskQueue, TaskExecution, Alert
from utils.robot_api import RobotAPIClient
from extensions import db
from flask import current_app as app
import json

logger = logging.getLogger(__name__)

class TaskExecutor:
    """Manages task execution across multiple robots"""
    
    def __init__(self):
        self.executing_robots = {}  # robot_id -> execution_info
        self.stop_flags = {}  # robot_id -> stop_flag
        self.lock = threading.Lock()
    
    def is_robot_executing(self, robot_id):
        """Check if robot is currently executing tasks"""
        with self.lock:
            return robot_id in self.executing_robots
    
    def get_executing_robots(self):
        """Get list of robots currently executing tasks"""
        with self.lock:
            return list(self.executing_robots.keys())
    
    def stop_robot_execution(self, robot_id):
        """Stop task execution for a specific robot"""
        with self.lock:
            if robot_id in self.executing_robots:
                self.stop_flags[robot_id] = True
                return True
            return False
    
    def execute_robot_queue(self, robot_id):
        """Execute all pending tasks in robot's queue"""
        with app.app_context():
            try:
                with self.lock:
                    if robot_id in self.executing_robots:
                        logger.warning(f"Robot {robot_id} is already executing tasks")
                        return
                    
                    self.executing_robots[robot_id] = {
                        'started_at': datetime.utcnow(),
                        'current_task': None
                    }
                    self.stop_flags[robot_id] = False
                
                robot = Robot.query.get(robot_id)
                if not robot:
                    logger.error(f"Robot {robot_id} not found")
                    return
                
                robot.update_status('busy')
                logger.info(f"Starting task execution for robot {robot.name}")
                
                # Get pending tasks in order
                pending_tasks = TaskQueue.query.filter_by(
                    robot_id=robot_id,
                    status='pending'
                ).order_by(TaskQueue.position).all()
                
                if not pending_tasks:
                    logger.info(f"No pending tasks for robot {robot.name}")
                    robot.update_status('online')
                    return
                
                client = RobotAPIClient(robot)
                
                # Execute each task in the queue
                for queue_item in pending_tasks:
                    if self.stop_flags.get(robot_id, False):
                        logger.info(f"Execution stopped for robot {robot.name}")
                        break
                    
                    success = self._execute_queue_item(client, queue_item)
                    
                    if not success:
                        logger.error(f"Task execution failed for robot {robot.name}")
                        self._create_alert(robot_id, 'error', 
                                         'Task Execution Failed',
                                         f'Failed to execute task: {queue_item.task.name}')
                        break
                
                # Update robot status
                if robot.status == 'busy':
                    robot.update_status('online')
                
                logger.info(f"Completed task execution for robot {robot.name}")
                
            except Exception as e:
                logger.error(f"Error in task execution for robot {robot_id}: {e}")
                robot = Robot.query.get(robot_id)
                if robot:
                    robot.update_status('error')
                    self._create_alert(robot_id, 'critical',
                                     'Task Execution Error',
                                     f'Critical error during task execution: {str(e)}')
            finally:
                with self.lock:
                    self.executing_robots.pop(robot_id, None)
                    self.stop_flags.pop(robot_id, None)
                db.session.commit()
    
    def _execute_queue_item(self, client, queue_item):
        """Execute a single queue item with loops and delays"""
        try:
            # Update queue item status
            queue_item.status = 'executing'
            db.session.commit()
            
            # Create task execution record
            execution = TaskExecution(
                robot_id=queue_item.robot_id,
                task_id=queue_item.task_id,
                queue_item_id=queue_item.id,
                status='pending'
            )
            db.session.add(execution)
            db.session.commit()
            
            # Update executing robots info
            with self.lock:
                if queue_item.robot_id in self.executing_robots:
                    self.executing_robots[queue_item.robot_id]['current_task'] = execution.id
            
            # Execute the task with loops
            total_loops = queue_item.loop_count
            successful_loops = 0
            
            for loop in range(total_loops):
                if self.stop_flags.get(queue_item.robot_id, False):
                    execution.status = 'cancelled'
                    execution.completed_at = datetime.utcnow()
                    db.session.commit()
                    return False
                
                # Update progress
                progress = (loop / total_loops) * 100
                execution.update_progress(progress, f'Loop {loop + 1}/{total_loops}')
                
                # Mark as started on first loop
                if loop == 0:
                    estimated_duration = queue_item.task.estimated_duration or 60
                    total_estimated = estimated_duration * total_loops + queue_item.delay_after
                    execution.mark_started(total_estimated)
                
                # Execute the actual task
                task_success = self._execute_single_task(client, queue_item.task, execution)
                
                if task_success:
                    successful_loops += 1
                else:
                    logger.error(f"Task failed on loop {loop + 1}")
                    break
                
                # Wait between loops (except on last loop)
                if loop < total_loops - 1 and not self.stop_flags.get(queue_item.robot_id, False):
                    time.sleep(2)  # Short delay between loops
            
            # Add delay after task completion
            if queue_item.delay_after > 0 and not self.stop_flags.get(queue_item.robot_id, False):
                execution.update_progress(95, f'Waiting {queue_item.delay_after} seconds')
                time.sleep(queue_item.delay_after)
            
            # Mark execution as completed or failed
            if successful_loops == total_loops:
                execution.mark_completed({
                    'successful_loops': successful_loops,
                    'total_loops': total_loops
                })
                queue_item.status = 'completed'
                success = True
            else:
                execution.mark_failed(f'Only {successful_loops}/{total_loops} loops completed successfully')
                queue_item.status = 'failed'
                success = False
            
            db.session.commit()
            return success
            
        except Exception as e:
            logger.error(f"Error executing queue item {queue_item.id}: {e}")
            execution.mark_failed(str(e))
            queue_item.status = 'failed'
            db.session.commit()
            return False
    
    def _execute_single_task(self, client, task, execution):
        """Execute a single task on the robot"""
        try:
            execution.update_progress(execution.progress_percentage, f'Executing {task.name}')
            
            # Get task parameters
            parameters = task.get_parameters()
            
            # Execute task via robot API
            success, result = client.execute_task(task.task_type, parameters)
            
            if success:
                logger.info(f"Task {task.name} executed successfully")
                return True
            else:
                logger.error(f"Task {task.name} failed: {result}")
                execution.error_message = str(result)
                db.session.commit()
                return False
                
        except Exception as e:
            logger.error(f"Error executing task {task.name}: {e}")
            execution.error_message = str(e)
            db.session.commit()
            return False
    
    def _create_alert(self, robot_id, level, title, message):
        """Create an alert for task execution issues"""
        try:
            alert = Alert(
                robot_id=robot_id,
                level=level,
                title=title,
                message=message
            )
            db.session.add(alert)
            db.session.commit()
        except Exception as e:
            logger.error(f"Failed to create alert: {e}")
    
    def cleanup_old_executions(self):
        """Clean up old completed executions"""
        with app.app_context():
            try:
                # Remove executions older than 7 days
                cutoff_date = datetime.utcnow() - timedelta(days=7)
                
                old_executions = TaskExecution.query.filter(
                    TaskExecution.status.in_(['completed', 'failed', 'cancelled']),
                    TaskExecution.completed_at < cutoff_date
                ).delete()
                
                # Remove completed queue items older than 1 day
                queue_cutoff = datetime.utcnow() - timedelta(days=1)
                old_queue_items = TaskQueue.query.filter(
                    TaskQueue.status.in_(['completed', 'failed']),
                    TaskQueue.created_at < queue_cutoff
                ).delete()
                
                db.session.commit()
                logger.info(f"Cleaned up {old_executions} old executions and {old_queue_items} old queue items")
                
            except Exception as e:
                logger.error(f"Error during cleanup: {e}")
                db.session.rollback()

# Global task executor instance
task_executor = TaskExecutor()

def start_cleanup_scheduler():
    """Start background cleanup scheduler"""
    def cleanup_worker():
        while True:
            time.sleep(3600)  # Run every hour
            task_executor.cleanup_old_executions()
    
    thread = threading.Thread(target=cleanup_worker)
    thread.daemon = True
    thread.start()