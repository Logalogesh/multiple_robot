import psutil
import time

def print_system_metrics():
    print("----- System Metrics -----")
    
    # CPU usage stats
    cpu_percent = psutil.cpu_percent(interval=1)
    print(f"CPU Usage: {cpu_percent}%")
    print("psutil",psutil)
    # Memory usage stats
    memory = psutil.virtual_memory()
    print(f"Total Memory: {memory.total / (1024 ** 3):.2f} GB")
    print(f"Used Memory: {memory.used / (1024 ** 3):.2f} GB")
    print(f"Available Memory: {memory.available / (1024 ** 3):.2f} GB")
    print(f"Memory Usage: {memory.percent}%")
    
    # Disk usage stats
    disk = psutil.disk_usage('/')
    print(disk)
    print(f"Total Disk: {disk.total / (1024 ** 3):.2f} GB")
    print(f"Used Disk: {disk.used / (1024 ** 3):.2f} GB")
    print(f"Free Disk: {disk.free / (1024 ** 3):.2f} GB")
    print(f"Disk Usage: {disk.percent}%")
    
    # Network stats
    net = psutil.net_io_counters()
    print(f"Bytes Sent: {net.bytes_sent / (1024 ** 2):.2f} MB")
    print(f"Bytes Received: {net.bytes_recv / (1024 ** 2):.2f} MB")
    print(psutil.sensors_battery())
    print(psutil.users())

    print("\n-------------------------\n")

if __name__ == "__main__":
    while True:
        print_system_metrics()
        time.sleep(2)  # Update every 2 seconds
