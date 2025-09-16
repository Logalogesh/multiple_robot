import requests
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
    # 🔎 Check ROSBridge TCP connectivity
    ros_connected = check_ros_connection(robot_ip, ros_port)
    print(ros_connected)
    if not ros_connected:
        return {"connected": False, "status": "disconnected"}

    # 🔎 Call /robot_pose API on the robot's application port
    try:
        url = f"http://{robot_ip}:{robot_port}/map_data"
        resp = requests.get(url, timeout=2)
        if resp.status_code == 200:
            data = resp.json()
            if data:  # if poseData exists
                return {
                    "connected": True,
                    "status": data.get("status", "idle"),  # use status field if available
                }
            else:
                return {"connected": True, "status": "idle"}  # fallback
        else:
            return {"connected": False, "status": "disconnected"}
    except Exception as e:
        return {"connected": False, "status": "disconnected", "error": str(e)}
print(get_robot_pose_status('192.168.0.221',2000))
