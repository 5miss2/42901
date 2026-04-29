from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required
from app.models import ChargingStation, Reservation
from datetime import datetime, timedelta

charging_station = Blueprint('charging_station', __name__)


@charging_station.route('/')
@login_required
def list():
    stations = ChargingStation.query.all()
    return render_template('charging_station/list.html', stations=stations)


@charging_station.route('/map')
@login_required
def map_view():
    stations = ChargingStation.query.all()
    stations_json = []
    for station in stations:
        stations_json.append({
            'id': station.id,
            'name': station.name,
            'location': station.location,
            'latitude': station.latitude,
            'longitude': station.longitude,
            'status': station.status,
            'price_per_hour': station.price_per_hour,
            'power': station.power,
            'type': station.type
        })
    return render_template('charging_station/map.html', stations=stations_json)


@charging_station.route('/<int:station_id>')
@login_required
def detail(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    today = datetime.now().date()
    tomorrow = today + timedelta(days=1)
    
    today_slots = station.get_available_slots(today)
    tomorrow_slots = station.get_available_slots(tomorrow)
    
    return render_template(
        'charging_station/detail.html',
        station=station,
        today_slots=today_slots,
        tomorrow_slots=tomorrow_slots,
        today=today,
        tomorrow=tomorrow
    )


@charging_station.route('/search', methods=['GET', 'POST'])
@login_required
def search():
    stations = ChargingStation.query.all()
    
    if request.method == 'POST':
        keyword = request.form.get('keyword', '').strip()
        status = request.form.get('status', '')
        type_filter = request.form.get('type', '')
        
        query = ChargingStation.query
        
        if keyword:
            query = query.filter(
                ChargingStation.name.contains(keyword) |
                ChargingStation.location.contains(keyword)
            )
        
        if status:
            query = query.filter_by(status=status)
        
        if type_filter:
            query = query.filter_by(type=type_filter)
        
        stations = query.all()
    
    return render_template('charging_station/search.html', stations=stations)


@charging_station.route('/api/available-slots/<int:station_id>', methods=['GET'])
@login_required
def get_available_slots(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    date_str = request.args.get('date')
    if date_str:
        try:
            date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            date = datetime.now().date()
    else:
        date = datetime.now().date()
    
    slots = station.get_available_slots(date)
    
    slots_json = []
    for slot in slots:
        slots_json.append({
            'start': slot['start'].strftime('%H:%M'),
            'end': slot['end'].strftime('%H:%M'),
            'available': slot['available']
        })
    
    return jsonify({
        'success': True,
        'date': date.strftime('%Y-%m-%d'),
        'slots': slots_json
    })
