from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required
from app.models import ChargingStation, Reservation, get_current_utc_time
from app.utils import sanitize_input
from datetime import datetime, timedelta
import logging

logger = logging.getLogger(__name__)

charging_station = Blueprint('charging_station', __name__)


@charging_station.route('/')
@login_required
def list():
    stations = ChargingStation.query.order_by(ChargingStation.name).all()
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
    
    now = get_current_utc_time()
    today = now.date()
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
    query = ChargingStation.query
    
    if request.method == 'POST':
        keyword = request.form.get('keyword', '').strip()
        status = request.form.get('status', '')
        type_filter = request.form.get('type', '')
        
        if keyword:
            keyword = sanitize_input(keyword, max_length=100)
            if keyword:
                query = query.filter(
                    ChargingStation.name.contains(keyword) |
                    ChargingStation.location.contains(keyword)
                )
        
        if status:
            if ChargingStation.is_valid_status(None, status):
                query = query.filter_by(status=status)
        
        if type_filter:
            if type_filter in ChargingStation.VALID_TYPES:
                query = query.filter_by(type=type_filter)
    
    stations = query.order_by(ChargingStation.name).all()
    
    return render_template('charging_station/search.html', stations=stations)


@charging_station.route('/api/available-slots/<int:station_id>', methods=['GET'])
@login_required
def get_available_slots(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    date_str = request.args.get('date')
    now = get_current_utc_time()
    
    if date_str:
        try:
            date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            date = now.date()
    else:
        date = now.date()
    
    min_date = now.date()
    max_date = min_date + timedelta(days=7)
    
    if date < min_date:
        return jsonify({
            'success': False,
            'message': '不能查询过去日期的时段'
        })
    
    if date > max_date:
        return jsonify({
            'success': False,
            'message': '最多只能查询未来7天的时段'
        })
    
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
