from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import (
    Order, Reservation, ChargingStation, Notification, 
    FeeCalculationLog, get_current_utc_time
)
from app.utils import create_notification, log_operation
from decimal import Decimal
import logging
import json

logger = logging.getLogger(__name__)

order = Blueprint('order', __name__)


def process_payment(order_obj, payment_method, user):
    """处理支付逻辑"""
    if not order_obj.can_pay():
        return False, '该订单已支付或已取消'
    
    total_amount = order_obj.get_total_amount_decimal()
    
    before_balance = user.get_balance_decimal()
    
    if payment_method == '余额支付':
        user_balance = before_balance
        
        if user_balance < total_amount:
            return False, f'余额不足，请先充值。当前余额：¥{user_balance:.2f}，需要支付：¥{total_amount:.2f}'
        
        after_balance = user_balance - total_amount
        user.set_balance_decimal(after_balance)
    else:
        after_balance = before_balance
        pass
    
    order_obj.set_paid_amount_decimal(total_amount)
    order_obj.payment_method = payment_method
    order_obj.payment_time = get_current_utc_time()
    order_obj.status = '已支付'
    
    FeeCalculationLog.create_log(
        user_id=user.id,
        fee_type='payment',
        amount=total_amount,
        before_balance=before_balance,
        after_balance=after_balance,
        reservation_id=order_obj.reservation_id,
        order_id=order_obj.id,
        description=f'订单支付成功，支付方式：{payment_method}'
    )
    
    return True, f'支付成功，金额：¥{total_amount:.2f}'


def process_refund(order_obj, user, reason='用户取消'):
    """处理退款逻辑"""
    if not order_obj.can_refund():
        return False, '该订单不支持退款'
    
    paid_amount = order_obj.get_paid_amount_decimal()
    
    if paid_amount <= Decimal('0.00'):
        return False, '该订单没有支付记录，无法退款'
    
    reservation = Reservation.query.get(order_obj.reservation_id) if order_obj.reservation_id else None
    refund_amount = paid_amount
    cancellation_fee = Decimal('0.00')
    
    if reservation:
        refund_amount, fee_reason = reservation.get_cancellation_refund_amount()
        cancellation_fee = paid_amount - refund_amount
    
    before_balance = user.get_balance_decimal()
    after_balance = before_balance + refund_amount
    
    user.set_balance_decimal(after_balance)
    order_obj.status = '已退款'
    order_obj.set_refund_amount_decimal(refund_amount)
    order_obj.set_cancellation_fee_decimal(cancellation_fee)
    
    details = {
        'reason': reason,
        'paid_amount': str(paid_amount),
        'cancellation_fee': str(cancellation_fee),
        'refund_amount': str(refund_amount)
    }
    
    FeeCalculationLog.create_log(
        user_id=user.id,
        fee_type='refund',
        amount=refund_amount,
        before_balance=before_balance,
        after_balance=after_balance,
        reservation_id=order_obj.reservation_id,
        order_id=order_obj.id,
        description=f'订单退款成功：{reason}',
        details=json.dumps(details, ensure_ascii=False)
    )
    
    if cancellation_fee > Decimal('0.00'):
        FeeCalculationLog.create_log(
            user_id=user.id,
            fee_type='cancellation_fee',
            amount=cancellation_fee,
            before_balance=before_balance,
            after_balance=before_balance,
            reservation_id=order_obj.reservation_id,
            order_id=order_obj.id,
            description=f'订单取消费用'
        )
    
    return True, f'退款成功，金额：¥{refund_amount:.2f}'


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
    
    total_amount = order_obj.get_total_amount_decimal()
    user_balance = current_user.get_balance_decimal()
    can_pay_by_balance = user_balance >= total_amount
    
    if request.method == 'POST':
        payment_method = request.form.get('payment_method', '余额支付')
        
        if payment_method not in ['余额支付', '模拟支付']:
            flash('无效的支付方式', 'danger')
            return redirect(url_for('order.pay', order_id=order_id))
        
        if payment_method == '余额支付' and not can_pay_by_balance:
            flash(f'余额不足，请先充值。当前余额：¥{user_balance:.2f}，需要支付：¥{total_amount:.2f}', 'danger')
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
                f'订单 {order_obj.order_no} 支付成功，金额：¥{total_amount:.2f}，充电桩：{station.name}',
                '支付通知',
                commit=False
            )
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'PAYMENT_SUCCESS',
                f'订单 {order_obj.order_no} 支付成功，金额：¥{total_amount:.2f}，支付方式：{payment_method}'
            )
            
            flash(f'支付成功！金额：¥{total_amount:.2f}', 'success')
            return redirect(url_for('order.detail', order_id=order_id))
            
        except Exception as e:
            logger.error(f'支付失败: {str(e)}')
            db.session.rollback()
            flash('支付失败，请稍后重试', 'danger')
            return redirect(url_for('order.pay', order_id=order_id))
    
    return render_template(
        'order/pay.html', 
        order=order_obj,
        can_pay_by_balance=can_pay_by_balance,
        user_balance=user_balance
    )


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
    
    total_amount = order_obj.get_total_amount_decimal()
    
    if payment_method == '余额支付':
        user_balance = current_user.get_balance_decimal()
        if user_balance < total_amount:
            return jsonify({
                'success': False, 
                'message': f'余额不足，请先充值。当前余额：¥{user_balance:.2f}'
            })
    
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
            f'订单 {order_obj.order_no} 支付成功，金额：¥{total_amount:.2f}，充电桩：{station.name}',
            '支付通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'PAYMENT_SUCCESS',
            f'订单 {order_obj.order_no} 支付成功，金额：¥{total_amount:.2f}'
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
        success, message = process_refund(order_obj, current_user, '用户申请退款')
        
        if not success:
            flash(message, 'danger')
            return redirect(url_for('order.detail', order_id=order_id))
        
        reservation = Reservation.query.get(order_obj.reservation_id) if order_obj.reservation_id else None
        if reservation:
            if reservation.status in ['已预约', '待支付']:
                reservation.status = '已取消'
        
        create_notification(
            current_user.id,
            '退款成功',
            message,
            '支付通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'REFUND_SUCCESS',
            f'订单 {order_obj.order_no} 退款成功，{message}'
        )
        
        flash(f'退款成功！{message}', 'success')
        
    except Exception as e:
        logger.error(f'退款失败: {str(e)}')
        db.session.rollback()
        flash('退款失败，请稍后重试', 'danger')
    
    return redirect(url_for('order.detail', order_id=order_id))
