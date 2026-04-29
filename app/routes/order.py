from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import Order, Reservation, ChargingStation, Notification, get_current_utc_time
from app.utils import create_notification, log_operation
from decimal import Decimal
import logging

logger = logging.getLogger(__name__)

order = Blueprint('order', __name__)


def process_payment(order_obj, payment_method, user):
    """处理支付逻辑"""
    if not order_obj.can_pay():
        return False, '该订单已支付或已取消'
    
    total_amount = order_obj.get_total_amount_decimal()
    
    if payment_method == '余额支付':
        user_balance = user.get_balance_decimal()
        
        if user_balance < total_amount:
            return False, '余额不足，请先充值'
        
        user.set_balance_decimal(user_balance - total_amount)
    else:
        pass
    
    order_obj.set_paid_amount_decimal(total_amount)
    order_obj.payment_method = payment_method
    order_obj.payment_time = get_current_utc_time()
    order_obj.status = '已支付'
    
    return True, '支付成功'


@order.route('/<int:order_id>')
@login_required
def detail(order_id):
    order_obj = Order.query.get_or_404(order_id)
    
    if order_obj.user_id != current_user.id and not current_user.is_admin:
        flash('无权访问此订单', 'danger')
        return redirect(url_for('main.index'))
    
    reservation = Reservation.query.get(order_obj.reservation_id) if order_obj.reservation_id else None
    station = ChargingStation.query.get(order_obj.station_id)
    
    return render_template(
        'order/detail.html',
        order=order_obj,
        reservation=reservation,
        station=station
    )


@order.route('/my')
@login_required
def my_orders():
    status_filter = request.args.get('status', '')
    
    query = Order.query.filter_by(user_id=current_user.id)
    
    if status_filter:
        if not Order.is_valid_status(None, status_filter):
            flash('无效的订单状态', 'warning')
        else:
            query = query.filter_by(status=status_filter)
    
    orders = query.order_by(Order.created_at.desc()).all()
    
    return render_template(
        'order/my_orders.html',
        orders=orders,
        current_status=status_filter
    )


@order.route('/pay/<int:order_id>', methods=['GET', 'POST'])
@login_required
def pay(order_id):
    order_obj = Order.query.get_or_404(order_id)
    
    if order_obj.user_id != current_user.id:
        flash('无权支付此订单', 'danger')
        return redirect(url_for('main.index'))
    
    if not order_obj.can_pay():
        flash('该订单已支付或已取消', 'danger')
        return redirect(url_for('order.detail', order_id=order_id))
    
    if request.method == 'POST':
        payment_method = request.form.get('payment_method', '余额支付')
        
        if payment_method not in ['余额支付', '模拟支付']:
            flash('无效的支付方式', 'danger')
            return redirect(url_for('order.pay', order_id=order_id))
        
        try:
            success, message = process_payment(order_obj, payment_method, current_user)
            
            if not success:
                flash(message, 'danger')
                return redirect(url_for('order.pay', order_id=order_id))
            
            reservation = Reservation.query.get(order_obj.reservation_id) if order_obj.reservation_id else None
            if reservation:
                if reservation.status == '待支付':
                    reservation.status = '已预约'
            
            station = ChargingStation.query.get(order_obj.station_id)
            
            create_notification(
                current_user.id,
                '支付成功',
                f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.get_total_amount_decimal():.2f}，充电桩：{station.name}',
                '支付通知',
                commit=False
            )
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'PAYMENT_SUCCESS',
                f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.get_total_amount_decimal():.2f}'
            )
            
            flash('支付成功！', 'success')
            return redirect(url_for('order.detail', order_id=order_id))
            
        except Exception as e:
            logger.error(f'支付失败: {str(e)}')
            db.session.rollback()
            flash('支付失败，请稍后重试', 'danger')
            return redirect(url_for('order.pay', order_id=order_id))
    
    return render_template('order/pay.html', order=order_obj)


@order.route('/api/pay/<int:order_id>', methods=['POST'])
@login_required
def api_pay(order_id):
    order_obj = Order.query.get_or_404(order_id)
    
    if order_obj.user_id != current_user.id:
        return jsonify({'success': False, 'message': '无权支付此订单'})
    
    if not order_obj.can_pay():
        return jsonify({'success': False, 'message': '该订单已支付或已取消'})
    
    payment_method = request.json.get('payment_method', '余额支付')
    
    if payment_method not in ['余额支付', '模拟支付']:
        return jsonify({'success': False, 'message': '无效的支付方式'})
    
    try:
        success, message = process_payment(order_obj, payment_method, current_user)
        
        if not success:
            return jsonify({'success': False, 'message': message})
        
        reservation = Reservation.query.get(order_obj.reservation_id) if order_obj.reservation_id else None
        if reservation:
            if reservation.status == '待支付':
                reservation.status = '已预约'
        
        station = ChargingStation.query.get(order_obj.station_id)
        
        create_notification(
            current_user.id,
            '支付成功',
            f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.get_total_amount_decimal():.2f}，充电桩：{station.name}',
            '支付通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'PAYMENT_SUCCESS',
            f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.get_total_amount_decimal():.2f}'
        )
        
        return jsonify({
            'success': True,
            'message': '支付成功',
            'redirect_url': url_for('order.detail', order_id=order_id)
        })
        
    except Exception as e:
        logger.error(f'API支付失败: {str(e)}')
        db.session.rollback()
        return jsonify({'success': False, 'message': '支付失败，请稍后重试'})


@order.route('/refund/<int:order_id>', methods=['POST'])
@login_required
def refund(order_id):
    order_obj = Order.query.get_or_404(order_id)
    
    if order_obj.user_id != current_user.id and not current_user.is_admin:
        flash('无权操作此订单', 'danger')
        return redirect(url_for('main.index'))
    
    if not order_obj.can_refund():
        flash('该订单不支持退款', 'danger')
        return redirect(url_for('order.detail', order_id=order_id))
    
    paid_amount = order_obj.get_paid_amount_decimal()
    
    if paid_amount <= Decimal('0.00'):
        flash('该订单没有支付记录，无法退款', 'danger')
        return redirect(url_for('order.detail', order_id=order_id))
    
    try:
        current_balance = current_user.get_balance_decimal()
        current_user.set_balance_decimal(current_balance + paid_amount)
        
        order_obj.status = '已退款'
        
        reservation = Reservation.query.get(order_obj.reservation_id) if order_obj.reservation_id else None
        if reservation:
            if reservation.status in ['已预约', '待支付']:
                reservation.status = '已取消'
        
        create_notification(
            current_user.id,
            '退款成功',
            f'订单 {order_obj.order_no} 退款成功，退款金额：¥{paid_amount:.2f}',
            '支付通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'REFUND_SUCCESS',
            f'订单 {order_obj.order_no} 退款成功，金额：¥{paid_amount:.2f}'
        )
        
        flash('退款成功！', 'success')
        
    except Exception as e:
        logger.error(f'退款失败: {str(e)}')
        db.session.rollback()
        flash('退款失败，请稍后重试', 'danger')
    
    return redirect(url_for('order.detail', order_id=order_id))
