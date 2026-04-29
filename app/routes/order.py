from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import Order, Reservation, ChargingStation, Notification
from datetime import datetime

order = Blueprint('order', __name__)


def create_notification(user_id, title, content, notification_type='系统通知'):
    notification = Notification(
        user_id=user_id,
        title=title,
        content=content,
        type=notification_type
    )
    db.session.add(notification)
    db.session.commit()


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
    
    if order_obj.status != '待支付':
        flash('该订单已支付或已取消', 'danger')
        return redirect(url_for('order.detail', order_id=order_id))
    
    if request.method == 'POST':
        payment_method = request.form.get('payment_method', '余额支付')
        
        if payment_method == '余额支付':
            if current_user.balance < order_obj.total_amount:
                flash('余额不足，请先充值', 'danger')
                return redirect(url_for('order.pay', order_id=order_id))
            
            try:
                current_user.balance -= order_obj.total_amount
                order_obj.paid_amount = order_obj.total_amount
                order_obj.payment_method = payment_method
                order_obj.payment_time = datetime.now()
                order_obj.status = '已支付'
                
                db.session.commit()
                
                station = ChargingStation.query.get(order_obj.station_id)
                create_notification(
                    current_user.id,
                    '支付成功',
                    f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.total_amount:.2f}，充电桩：{station.name}',
                    '支付通知'
                )
                
                flash('支付成功！', 'success')
                return redirect(url_for('order.detail', order_id=order_id))
                
            except Exception as e:
                db.session.rollback()
                flash('支付失败，请稍后重试', 'danger')
                return redirect(url_for('order.pay', order_id=order_id))
        
        else:
            try:
                order_obj.paid_amount = order_obj.total_amount
                order_obj.payment_method = payment_method
                order_obj.payment_time = datetime.now()
                order_obj.status = '已支付'
                
                db.session.commit()
                
                station = ChargingStation.query.get(order_obj.station_id)
                create_notification(
                    current_user.id,
                    '支付成功',
                    f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.total_amount:.2f}，充电桩：{station.name}',
                    '支付通知'
                )
                
                flash('支付成功！', 'success')
                return redirect(url_for('order.detail', order_id=order_id))
                
            except Exception as e:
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
    
    if order_obj.status != '待支付':
        return jsonify({'success': False, 'message': '该订单已支付或已取消'})
    
    payment_method = request.json.get('payment_method', '余额支付')
    
    if payment_method == '余额支付':
        if current_user.balance < order_obj.total_amount:
            return jsonify({'success': False, 'message': '余额不足，请先充值'})
        
        try:
            current_user.balance -= order_obj.total_amount
            order_obj.paid_amount = order_obj.total_amount
            order_obj.payment_method = payment_method
            order_obj.payment_time = datetime.now()
            order_obj.status = '已支付'
            
            db.session.commit()
            
            station = ChargingStation.query.get(order_obj.station_id)
            create_notification(
                current_user.id,
                '支付成功',
                f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.total_amount:.2f}，充电桩：{station.name}',
                '支付通知'
            )
            
            return jsonify({
                'success': True,
                'message': '支付成功',
                'redirect_url': url_for('order.detail', order_id=order_id)
            })
            
        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'message': '支付失败，请稍后重试'})
    
    else:
        try:
            order_obj.paid_amount = order_obj.total_amount
            order_obj.payment_method = payment_method
            order_obj.payment_time = datetime.now()
            order_obj.status = '已支付'
            
            db.session.commit()
            
            station = ChargingStation.query.get(order_obj.station_id)
            create_notification(
                current_user.id,
                '支付成功',
                f'订单 {order_obj.order_no} 支付成功，金额：¥{order_obj.total_amount:.2f}，充电桩：{station.name}',
                '支付通知'
            )
            
            return jsonify({
                'success': True,
                'message': '支付成功',
                'redirect_url': url_for('order.detail', order_id=order_id)
            })
            
        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'message': '支付失败，请稍后重试'})


@order.route('/refund/<int:order_id>', methods=['POST'])
@login_required
def refund(order_id):
    order_obj = Order.query.get_or_404(order_id)
    
    if order_obj.user_id != current_user.id and not current_user.is_admin:
        flash('无权操作此订单', 'danger')
        return redirect(url_for('main.index'))
    
    if order_obj.status not in ['已支付', '已预约']:
        flash('该订单不支持退款', 'danger')
        return redirect(url_for('order.detail', order_id=order_id))
    
    try:
        current_user.balance += order_obj.paid_amount
        order_obj.status = '已退款'
        
        db.session.commit()
        
        create_notification(
            current_user.id,
            '退款成功',
            f'订单 {order_obj.order_no} 退款成功，退款金额：¥{order_obj.paid_amount:.2f}',
            '支付通知'
        )
        
        flash('退款成功！', 'success')
    except Exception as e:
        db.session.rollback()
        flash('退款失败，请稍后重试', 'danger')
    
    return redirect(url_for('order.detail', order_id=order_id))
