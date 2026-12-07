"""SentinelIT Command Center: Flask dashboard prototype.

Status: prototype. Real parts: login, user management, host metrics (psutil), optional AWS
read-only calls. Static demo parts (clearly labelled in the UI): module statuses, the power-grid
view and sample threat rows. See docs/PROTOTYPE_STATUS.md.

Configuration (environment variables):
  SENTINELIT_SECRET_KEY       session signing key (random per start if unset: sessions reset)
  SENTINELIT_ADMIN_EMAIL      first admin account       (default admin@sentinelit.local)
  SENTINELIT_ADMIN_PASSWORD   first admin password, 12+ characters (random, printed once, if unset)
  SENTINELIT_DATABASE_URI     SQLAlchemy URI            (default sqlite:///sentinelit.db)
  SENTINELIT_ALLOWED_ORIGINS  comma-separated Socket.IO origins (default: same origin only)
  SENTINELIT_DEMO_DATA=1      insert clearly labelled sample threat rows
  SENTINELIT_HOST / SENTINELIT_PORT / SENTINELIT_DEBUG=1   server binding (default 127.0.0.1:5000)
"""
from flask import Flask, render_template, redirect, url_for, request, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, current_user, login_required
from werkzeug.security import check_password_hash, generate_password_hash
from datetime import datetime, timezone, timedelta
from flask_socketio import SocketIO
import boto3
import psutil
import threading
import time
import random
import secrets
import os

# --- App setup ---
DEMO_DATA = os.environ.get("SENTINELIT_DEMO_DATA") == "1"
DEMO_NOTICE = ("Prototype: module statuses, the power-grid view and any rows marked [DEMO] are "
               "static sample data, not live detections.")

app = Flask(__name__)
_secret = os.environ.get("SENTINELIT_SECRET_KEY")
if not _secret:
    print("WARNING: SENTINELIT_SECRET_KEY not set; using a random key (sessions reset on restart)")
app.config['SECRET_KEY'] = _secret or secrets.token_hex(32)
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get("SENTINELIT_DATABASE_URI", "sqlite:///sentinelit.db")
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
db = SQLAlchemy(app)
_origins = [o.strip() for o in os.environ.get("SENTINELIT_ALLOWED_ORIGINS", "").split(",") if o.strip()]
socketio = SocketIO(app, cors_allowed_origins=_origins or None)


@app.context_processor
def inject_demo_notice():
    return {"demo_notice": DEMO_NOTICE, "now_utc": datetime.now(timezone.utc)}


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp

# Login throttle: 5 failures per email+address in 15 minutes (in memory, single process).
_FAILED_LOGINS = {}
_MAX_FAILS, _WINDOW = 5, 15 * 60


def _throttled(key):
    now = time.time()
    _FAILED_LOGINS[key] = [t for t in _FAILED_LOGINS.get(key, []) if now - t < _WINDOW]
    return len(_FAILED_LOGINS[key]) >= _MAX_FAILS

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# --- Enhanced Models ---
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(50), default="user")
    last_seen = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    security_profile = db.Column(db.String(50), default="standard")
    department = db.Column(db.String(100), default="IT Security")
    endpoints_count = db.Column(db.Integer, default=0)
    threats_detected = db.Column(db.Integer, default=0)
    status = db.Column(db.String(50), default="active")

class ThreatLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    threat_type = db.Column(db.String(120))
    severity = db.Column(db.String(50))
    source_ip = db.Column(db.String(50))
    target_ip = db.Column(db.String(50))
    description = db.Column(db.Text)
    status = db.Column(db.String(50), default="new")
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    module_source = db.Column(db.String(100))

class SystemMetrics(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    cpu_usage = db.Column(db.Float)
    memory_usage = db.Column(db.Float)
    disk_usage = db.Column(db.Float)
    network_in = db.Column(db.Integer)
    network_out = db.Column(db.Integer)
    active_threats = db.Column(db.Integer)
    module_name = db.Column(db.String(100))

class SecurityModule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    status = db.Column(db.String(50), default="active")
    last_update = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    threats_detected = db.Column(db.Integer, default=0)
    alerts_generated = db.Column(db.Integer, default=0)
    description = db.Column(db.Text)

# --- AWS Integration Class ---
class AWSMonitor:
    def __init__(self):
        try:
            # Initialize AWS clients (you'll need to configure your AWS credentials)
            self.ec2 = boto3.client('ec2', region_name='us-east-1')
            self.cloudwatch = boto3.client('cloudwatch', region_name='us-east-1')
            self.s3 = boto3.client('s3')
            self.enabled = True
        except Exception as e:
            print(f"AWS not configured: {e}")
            self.enabled = False
    
    def get_ec2_instances(self):
        if not self.enabled:
            return []
        try:
            response = self.ec2.describe_instances()
            instances = []
            for reservation in response['Reservations']:
                for instance in reservation['Instances']:
                    instances.append({
                        'id': instance['InstanceId'],
                        'state': instance['State']['Name'],
                        'type': instance['InstanceType'],
                        'public_ip': instance.get('PublicIpAddress', 'N/A')
                    })
            return instances
        except Exception as e:
            print(f"Error getting EC2 instances: {e}")
            return []
    
    def get_cloudwatch_metrics(self):
        if not self.enabled:
            return {}
        try:
            # Get CPU utilization for all instances
            response = self.cloudwatch.get_metric_statistics(
                Namespace='AWS/EC2',
                MetricName='CPUUtilization',
                Dimensions=[],
                StartTime=datetime.utcnow() - timedelta(hours=1),
                EndTime=datetime.utcnow(),
                Period=300,
                Statistics=['Average']
            )
            return response.get('Datapoints', [])
        except Exception as e:
            print(f"Error getting CloudWatch metrics: {e}")
            return []

# --- Security Modules Monitor ---
class SecurityModulesMonitor:
    """Registry of the prototype's modules. Statuses are STATIC demo values: nothing here
    checks that a module is actually running. See docs/PROTOTYPE_STATUS.md."""
    def __init__(self):
        self.modules = {
            'ThreatDNA': {'status': 'active', 'alerts': 0, 'description': 'Advanced malware fingerprint detection'},
            'IoTMonitor': {'status': 'active', 'alerts': 0, 'description': 'IoT device monitoring with auto-isolation'},
            'WatchdogAI': {'status': 'active', 'alerts': 0, 'description': 'AI-powered behavioral analysis'},
            'MemoryWatch': {'status': 'active', 'alerts': 0, 'description': 'Memory usage and leak detection'},
            'CloudWatch': {'status': 'active', 'alerts': 0, 'description': 'Cloud infrastructure monitoring'},
            'PowerWatch': {'status': 'active', 'alerts': 0, 'description': 'Power grid stability monitoring'},
            'PacketShield': {'status': 'active', 'alerts': 0, 'description': 'Network packet analysis and filtering'},
            'StealthCam': {'status': 'active', 'alerts': 0, 'description': 'Webcam activity monitoring'},
            'PhantomStaff': {'status': 'active', 'alerts': 0, 'description': 'AI Helpdesk and security monitoring'},
            'Quarantine': {'status': 'active', 'alerts': 0, 'description': 'Automated threat isolation system'},
            'MailWatch': {'status': 'active', 'alerts': 0, 'description': 'Email security and phishing detection'},
            'PatchCheckV2': {'status': 'active', 'alerts': 0, 'description': 'Vulnerability assessment and patching'},
            'SIEMCore': {'status': 'active', 'alerts': 0, 'description': 'Security information and event management'},
            'ResurgWatch': {'status': 'active', 'alerts': 0, 'description': 'Advanced persistent threat detection'},
            'TravelTrap': {'status': 'active', 'alerts': 0, 'description': 'Email security and phishing prevention'},
            'PatternEngine': {'status': 'active', 'alerts': 0, 'description': 'Behavioral pattern analysis'},
            'USBWatch': {'status': 'active', 'alerts': 0, 'description': 'USB device monitoring and control'},
            'KernelWatch': {'status': 'active', 'alerts': 0, 'description': 'Kernel-level security monitoring'},
            'FTPWatch': {'status': 'active', 'alerts': 0, 'description': 'FTP traffic monitoring and analysis'}
        }
    
    def get_all_modules(self):
        return self.modules
    
    def update_module_status(self, module_name, status):
        if module_name in self.modules:
            self.modules[module_name]['status'] = status
    
    def increment_alerts(self, module_name):
        if module_name in self.modules:
            self.modules[module_name]['alerts'] += 1

# --- Global instances ---
aws_monitor = AWSMonitor()
security_monitor = SecurityModulesMonitor()

# --- Real-time System Metrics ---
def get_real_system_metrics():
    try:
        # Get real system metrics
        cpu_percent = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        network = psutil.net_io_counters()
        
        return {
            'uptime': datetime.now(timezone.utc),
            'cpu_usage': cpu_percent,
            'memory_usage': memory.percent,
            'disk_usage': (disk.used / disk.total) * 100,
            'network_io': {
                'bytes_recv': network.bytes_recv,
                'bytes_sent': network.bytes_sent
            },
            'network_in': network.bytes_recv,
            'network_out': network.bytes_sent,
            'active_processes': len(psutil.pids()),
            'boot_time': datetime.fromtimestamp(psutil.boot_time(), tz=timezone.utc)
        }
    except Exception as e:
        print(f"Error getting system metrics: {e}")
        return {
            'uptime': datetime.now(timezone.utc),
            'cpu_usage': 0,
            'memory_usage': 0,
            'disk_usage': 0,
            'network_io': {'bytes_recv': 0, 'bytes_sent': 0},
            'network_in': 0,
            'network_out': 0,
            'active_processes': 0,
            'boot_time': datetime.now(timezone.utc)
        }

# --- Background monitoring thread ---
def background_monitoring():
    while True:
        try:
            # Get real system metrics
            metrics = get_real_system_metrics()
            
            with app.app_context():
                # Store metrics in database (active_threats = open ThreatLog rows)
                metric_entry = SystemMetrics(
                    cpu_usage=metrics['cpu_usage'],
                    memory_usage=metrics['memory_usage'],
                    disk_usage=metrics['disk_usage'],
                    network_in=metrics['network_in'],
                    network_out=metrics['network_out'],
                    active_threats=ThreatLog.query.filter(ThreatLog.status != 'resolved').count(),
                    module_name='SystemMonitor'
                )
                db.session.add(metric_entry)
                db.session.commit()
                
                # Emit real-time data to connected clients
                socketio.emit('system_update', {
                    'metrics': {
                        'cpu_usage': metrics['cpu_usage'],
                        'memory_usage': metrics['memory_usage'],
                        'disk_usage': metrics['disk_usage'],
                        'network_in': metrics['network_in'] / (1024*1024),  # Convert to MB
                        'network_out': metrics['network_out'] / (1024*1024),
                        'active_processes': metrics['active_processes']
                    },
                    'modules': security_monitor.get_all_modules(),
                    'timestamp': datetime.now().isoformat()
                })
            
        except Exception as e:
            print(f"Background monitoring error: {e}")
        
        time.sleep(30)  # Update every 30 seconds

# Start background monitoring thread
monitoring_thread = threading.Thread(target=background_monitoring, daemon=True)
monitoring_thread.start()

# --- Helper function ---
def serialize_datetime(d):
    """Convert datetime objects in dict to ISO format"""
    if isinstance(d, dict):
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = v.isoformat()
            elif isinstance(v, dict):
                serialize_datetime(v)
    return d

# === API Routes for AJAX ===
@app.route('/api/system_metrics')
@login_required
def api_system_metrics():
    metrics = get_real_system_metrics()
    serializable_metrics = serialize_datetime(metrics.copy())
    return jsonify(serializable_metrics)

@app.route('/api/threat_logs')
@login_required
def api_threat_logs():
    threats = ThreatLog.query.order_by(ThreatLog.timestamp.desc()).limit(50).all()
    return jsonify([{
        'id': t.id,
        'timestamp': t.timestamp.isoformat() if t.timestamp else None,
        'threat_type': t.threat_type,
        'severity': t.severity,
        'source_ip': t.source_ip,
        'target_ip': t.target_ip,
        'description': t.description,
        'status': t.status,
        'module_source': t.module_source
    } for t in threats])

@app.route('/api/security_modules')
@login_required
def api_security_modules():
    modules = security_monitor.get_all_modules()
    return jsonify(modules)

@app.route('/api/aws_instances')
@login_required
def api_aws_instances():
    instances = aws_monitor.get_ec2_instances()
    return jsonify(instances)

@app.route('/api/user_statistics')
@login_required
def api_user_statistics():
    total_users = User.query.count()
    active_users = User.query.filter_by(status='active').count()
    investigating_users = User.query.filter_by(status='investigating').count()
    total_threats = ThreatLog.query.count()
    recent_threats = ThreatLog.query.filter(
        ThreatLog.timestamp >= datetime.now(timezone.utc) - timedelta(hours=24)
    ).count()
    
    return jsonify({
        'total_users': total_users,
        'active_users': active_users,
        'investigating_users': investigating_users,
        'total_threats_blocked': total_threats,
        'recent_threats': recent_threats,
        'uptime_hours': round((time.time() - psutil.boot_time()) / 3600, 1)
    })

# === Routes ===
@app.route('/')
def index():
    return redirect(url_for('dashboard') if current_user.is_authenticated else url_for('login'))

@app.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        if not email or not password:
            flash('Provide email and password','error')
            return render_template('login.html')
        key = (email.lower(), request.remote_addr)
        if _throttled(key):
            flash('Too many attempts. Try again later.', 'error')
            return render_template('login.html'), 429
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password):
            _FAILED_LOGINS.pop(key, None)
            login_user(user)
            user.last_seen = datetime.now(timezone.utc)
            db.session.commit()
            return redirect(url_for('dashboard'))
        _FAILED_LOGINS.setdefault(key, []).append(time.time())
        flash('Invalid email or password','error')
    return render_template('login.html')

@app.route('/team_collaboration')
@login_required
def team_collaboration():
    return render_template('team_collaboration.html')

@app.route('/network_universe')
@login_required  
def network_universe():
    return render_template('network_universe.html')

@app.route('/attack_visualization') 
@login_required
def attack_visualization():
    return render_template('attack_visualization.html')

@app.route('/ar_mobile')
@login_required  
def ar_mobile():
    return render_template('ar_mobile.html')  # We'll build this next

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    try:
        # Get real system metrics
        system_metrics = get_real_system_metrics()
        
        # Get security module status
        modules = security_monitor.get_all_modules()
        
        # Calculate uptime
        uptime = datetime.now(timezone.utc) - system_metrics['uptime']
        
        # Get user statistics
        total_users = User.query.count()
        threats_today = ThreatLog.query.filter(
            ThreatLog.timestamp >= datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        ).count()
        
        data = {
            'connected_agents': len([m for m in modules.values() if m['status'] == 'active']),
            'user_count': total_users,
            'current_user': current_user.email,
            'user_role': current_user.role,
            'deployment_mode': "enterprise",
            'system_metrics': system_metrics,
            'uptime': str(uptime).split('.')[0],
            'threats_today': threats_today,
            'active_modules': modules,
            'aws_enabled': aws_monitor.enabled
        }
        
        return render_template('dashboard.html', data=data, mode="enterprise")
        
    except Exception as e:
        print(f"Dashboard error: {e}")
        # Fallback data
        minimal_data = {
            'connected_agents': 0,
            'user_count': max(1, User.query.count()),
            'current_user': current_user.email,
            'user_role': current_user.role,
            'deployment_mode': "enterprise",
            'system_metrics': get_real_system_metrics(),
            'uptime': 'unavailable',
            'threats_today': 0,
            'active_modules': security_monitor.get_all_modules(),
            'aws_enabled': aws_monitor.enabled
        }
        return render_template('dashboard.html', data=minimal_data, mode="enterprise")

@app.route('/user_management')
@login_required
def user_management():
    if current_user.role != 'admin':
        flash('Access denied. Admin privileges required.', 'error')
        return redirect(url_for('dashboard'))
    
    users = User.query.all()
    
    # Get real statistics
    user_stats = {
        'total_users': len(users),
        'active_users': len([u for u in users if u.status == 'active']),
        'investigating_users': len([u for u in users if u.status == 'investigating']),
        'threats_blocked': ThreatLog.query.count(),
        'system_uptime': 98.7
    }
    
    return render_template('user_management.html', users=users, stats=user_stats)

@app.route('/add_user', methods=['POST'])
@login_required
def add_user():
    if current_user.role != 'admin':
        return jsonify({'success': False, 'message': 'Access denied'})
    
    try:
        email = request.form.get('email')
        role = request.form.get('role', 'user')
        department = request.form.get('department', 'IT Security')
        
        if User.query.filter_by(email=email).first():
            return jsonify({'success': False, 'message': 'User already exists'})
        
        if not email or '@' not in email:
            return jsonify({'success': False, 'message': 'A valid email is required'})
        if role not in ('user', 'analyst', 'admin'):
            return jsonify({'success': False, 'message': 'Unknown role'})

        # One-time temporary password, shown to the admin once and never stored in clear
        temp_password = secrets.token_urlsafe(12)
        
        new_user = User(
            email=email,
            password=generate_password_hash(temp_password),
            role=role,
            department=department,
            security_profile="enterprise",
            endpoints_count=0,
            threats_detected=0,
            status="active"
        )
        
        db.session.add(new_user)
        db.session.commit()
        
        return jsonify({
            'success': True, 
            'message': f'User added successfully. Temporary password: {temp_password}'
        })
        
    except Exception:
        db.session.rollback()
        app.logger.exception('add_user failed')
        return jsonify({'success': False, 'message': 'Could not add user'})

@app.route('/threat_logs')
@login_required
def threat_logs():
    threats = ThreatLog.query.order_by(ThreatLog.timestamp.desc()).limit(100).all()
    return render_template('threat_logs.html', threats=threats)

@app.route('/security_modules')
@login_required
def security_modules():
    modules = security_monitor.get_all_modules()
    return render_template('security_modules.html', modules=modules)

@app.route('/aws_dashboard')
@login_required
def aws_dashboard():
    instances = aws_monitor.get_ec2_instances()
    cloudwatch_data = aws_monitor.get_cloudwatch_metrics()
    return render_template('aws_dashboard.html', instances=instances, cloudwatch_data=cloudwatch_data)

# FIXED: Add the missing amp_grid_dashboard route
@app.route('/amp_grid_dashboard')
@login_required
def amp_grid_dashboard():
    """Power grid monitoring dashboard"""
    try:
        # Simulate power grid data
        grid_data = {
            'total_substations': 45,
            'active_substations': 43,
            'offline_substations': 2,
            'grid_load': 87.3,
            'voltage_stability': 98.9,
            'frequency': 50.02,
            'power_factor': 0.95,
            'recent_alerts': [
                {
                    'timestamp': datetime.now(timezone.utc) - timedelta(minutes=15),
                    'substation': 'Grid-North-07',
                    'alert': 'Voltage fluctuation detected',
                    'severity': 'medium'
                },
                {
                    'timestamp': datetime.now(timezone.utc) - timedelta(hours=2),
                    'substation': 'Grid-South-12',
                    'alert': 'Transformer overheating',
                    'severity': 'high'
                }
            ],
            'substations': [],
            'demo_data': True
        }
        
        # Generate substation data (random sample values for the demo view)
        for i in range(1, 16):
            grid_data['substations'].append({
                'id': f'Grid-North-{i:02d}', 
                'status': 'online', 
                'load': random.uniform(60, 95),  # noqa: S311  (demo data, not security-relevant) 
                'voltage': random.uniform(220, 240)  # noqa: S311  (demo data, not security-relevant)
            })
        
        for i in range(1, 16):
            grid_data['substations'].append({
                'id': f'Grid-South-{i:02d}', 
                'status': 'offline' if i == 12 else 'online', 
                'load': random.uniform(60, 95),  # noqa: S311  (demo data, not security-relevant) 
                'voltage': random.uniform(220, 240)  # noqa: S311  (demo data, not security-relevant)
            })
        
        for i in range(1, 16):
            grid_data['substations'].append({
                'id': f'Grid-East-{i:02d}', 
                'status': 'online', 
                'load': random.uniform(60, 95),  # noqa: S311  (demo data, not security-relevant) 
                'voltage': random.uniform(220, 240)  # noqa: S311  (demo data, not security-relevant)
            })
        
        return render_template('amp_grid_dashboard.html', grid_data=grid_data)
        
    except Exception:
        app.logger.exception('power grid dashboard failed')
        # Fallback minimal grid data
        minimal_grid = {
            'total_substations': 45,
            'active_substations': 43,
            'offline_substations': 2,
            'grid_load': 87.3,
            'voltage_stability': 98.9,
            'frequency': 50.02,
            'power_factor': 0.95,
            'recent_alerts': [],
            'demo_data': True,
            'substations': [{'id': f'Grid-{i:02d}', 'status': 'online', 'load': 75.0, 'voltage': 230.0} for i in range(1, 46)]
        }
        return render_template('amp_grid_dashboard.html', grid_data=minimal_grid)

# FIXED: Update user loader to use modern SQLAlchemy method
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))  # Updated from User.query.get()

# === SocketIO Events ===
@socketio.on('connect')
def handle_connect():
    print(f'Client connected: {request.sid}')

@socketio.on('disconnect')
def handle_disconnect():
    print(f'Client disconnected: {request.sid}')

# === Database initialization ===
def init_database():
    with app.app_context():
        db.create_all()
        
        # Create the first admin if there is none. No default password exists.
        if User.query.filter_by(role='admin').first() is None:
            admin_email = os.environ.get('SENTINELIT_ADMIN_EMAIL', 'admin@sentinelit.local')
            admin_password = os.environ.get('SENTINELIT_ADMIN_PASSWORD', '')
            generated = False
            if len(admin_password) < 12:
                if admin_password:
                    print("SENTINELIT_ADMIN_PASSWORD is shorter than 12 characters; generating one")
                admin_password, generated = secrets.token_urlsafe(16), True
            admin = User(
                email=admin_email,
                password=generate_password_hash(admin_password),
                role='admin',
                department='IT Security',
                security_profile='enterprise',
                endpoints_count=0,
                threats_detected=0,
                status='active'
            )
            db.session.add(admin)
            if generated:
                print(f"First admin: {admin_email}  password (shown once): {admin_password}")
        
        # Sample threat rows only when explicitly requested, and always labelled
        if DEMO_DATA and ThreatLog.query.count() == 0:
            sample_threats = [
                ThreatLog(
                    threat_type='Malware Detection',
                    severity='high',
                    source_ip='203.0.113.45',
                    target_ip='10.0.0.10',
                    description='[DEMO] sample row: ransomware-like file detected',
                    status='quarantined',
                    module_source='DEMO'
                ),
                ThreatLog(
                    threat_type='Suspicious USB Activity',
                    severity='medium',
                    source_ip='192.168.1.100',
                    target_ip='10.0.0.5',
                    description='[DEMO] sample row: unauthorised USB device',
                    status='investigating',
                    module_source='DEMO'
                ),
                ThreatLog(
                    threat_type='IoT Device Anomaly',
                    severity='medium',
                    source_ip='192.168.1.50',
                    target_ip='10.0.0.1',
                    description='[DEMO] sample row: IoT device behaving oddly',
                    status='isolated',
                    module_source='DEMO'
                )
            ]
            
            for threat in sample_threats:
                db.session.add(threat)
        
        # Initialize security modules in database
        for module_name, module_info in security_monitor.get_all_modules().items():
            existing = SecurityModule.query.filter_by(name=module_name).first()
            if not existing:
                new_module = SecurityModule(
                    name=module_name,
                    status=module_info['status'],
                    threats_detected=module_info['alerts'],
                    alerts_generated=module_info['alerts'],
                    description=module_info['description']
                )
                db.session.add(new_module)
        
        db.session.commit()
        print("Database initialised")

# === Main application startup ===
if __name__ == "__main__":
    try:
        init_database()
        print("🔐 SentinelIT Enterprise EDR Starting...")
        print("Host metrics monitoring enabled")
        print("☁️  AWS integration:", "enabled" if aws_monitor.enabled else "disabled")
        print("🛡️  Security modules active:", len(security_monitor.get_all_modules()))
        print("Starting Flask-SocketIO dev server")
        print("=== SentinelIT Enterprise Ready ===")
        
        # Development server only. For real use put gunicorn (eventlet/gevent) behind TLS.
        socketio.run(
            app,
            host=os.environ.get("SENTINELIT_HOST", "127.0.0.1"),
            port=int(os.environ.get("SENTINELIT_PORT", "5000")),
            debug=os.environ.get("SENTINELIT_DEBUG") == "1",
            allow_unsafe_werkzeug=True,
        )
    except Exception as e:
        print(f"❌ Application startup error: {e}")
        raise