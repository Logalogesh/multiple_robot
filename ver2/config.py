import os
from datetime import timedelta

class Config:
    # Basic Flask configuration
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'robot-fleet-manager-secret-key-change-in-production'
    
    # Database configuration
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or 'sqlite:///robot_fleet.db'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Session configuration
    PERMANENT_SESSION_LIFETIME = timedelta(hours=24)
    
    # Robot communication settings
    ROBOT_TIMEOUT = 30  # seconds
    ROBOT_RETRY_ATTEMPTS = 3
    ROBOT_RETRY_DELAY = 5  # seconds
    
    # Task execution settings
    TASK_STATUS_UPDATE_INTERVAL = 2  # seconds
    MAX_CONCURRENT_TASKS = 10
    
    # Logging
    LOG_LEVEL = 'INFO'
    LOG_FILE = 'logs/robot_fleet.log'
    
    # UI Settings
    ROBOTS_PER_PAGE = 20
    TASKS_PER_PAGE = 50
    ALERTS_PER_PAGE = 100
