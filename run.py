from app import create_app, db
from app.models import User, ChargingStation, Reservation, Order, Notification

app = create_app()


@app.shell_context_processor
def make_shell_context():
    return {
        'db': db,
        'User': User,
        'ChargingStation': ChargingStation,
        'Reservation': Reservation,
        'Order': Order,
        'Notification': Notification
    }


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
