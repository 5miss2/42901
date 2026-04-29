from flask import Blueprint, render_template
from flask_login import login_required, current_user

main = Blueprint('main', __name__)


@main.route('/')
@login_required
def index():
    return render_template('index.html')


@main.route('/dashboard')
@login_required
def dashboard():
    from app.models import ChargingStation, Reservation, Order, Notification
    
    stations = ChargingStation.query.count()
    available_stations = ChargingStation.query.filter_by(status='可用').count()
    my_reservations = Reservation.query.filter_by(user_id=current_user.id).count()
    my_orders = Order.query.filter_by(user_id=current_user.id).count()
    unread_notifications = Notification.query.filter_by(
        user_id=current_user.id, is_read=False
    ).count()
    
    return render_template(
        'dashboard.html',
        stations=stations,
        available_stations=available_stations,
        my_reservations=my_reservations,
        my_orders=my_orders,
        unread_notifications=unread_notifications
    )
