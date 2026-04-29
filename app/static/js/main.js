// 全局JavaScript工具函数

document.addEventListener('DOMContentLoaded', function() {
    // 初始化所有工具提示
    initTooltips();
    
    // 自动关闭警告消息
    initAutoDismissAlerts();
    
    // 初始化表单验证
    initFormValidation();
    
    // 初始化数字输入格式化
    initNumberInputs();
    
    // 初始化异步操作按钮
    initAsyncButtons();
    
    console.log('充电桩预约系统已加载');
});

// 初始化工具提示
function initTooltips() {
    // 这里可以实现自定义工具提示逻辑
    const tooltipElements = document.querySelectorAll('[data-bs-toggle="tooltip"]');
    if (typeof bootstrap !== 'undefined' && tooltipElements.length > 0) {
        tooltipElements.forEach(tooltipTriggerEl => {
            new bootstrap.Tooltip(tooltipTriggerEl);
        });
    }
}

// 自动关闭警告消息
function initAutoDismissAlerts() {
    const alerts = document.querySelectorAll('.alert');
    
    alerts.forEach(alert => {
        // 只有成功和信息提示会自动关闭
        if (alert.classList.contains('alert-success') || alert.classList.contains('alert-info')) {
            setTimeout(() => {
                const bsAlert = new bootstrap.Alert(alert);
                bsAlert.close();
            }, 5000);
        }
    });
}

// 表单验证
function initFormValidation() {
    const forms = document.querySelectorAll('form');
    
    forms.forEach(form => {
        form.addEventListener('submit', function(e) {
            // 检查是否有必填字段
            const requiredFields = form.querySelectorAll('[required]');
            let isValid = true;
            
            requiredFields.forEach(field => {
                if (!field.value.trim()) {
                    field.classList.add('is-invalid');
                    isValid = false;
                    
                    // 添加错误提示
                    const feedback = document.createElement('div');
                    feedback.className = 'invalid-feedback';
                    feedback.textContent = '此字段为必填项';
                    
                    if (!field.nextElementSibling || !field.nextElementSibling.classList.contains('invalid-feedback')) {
                        field.parentNode.appendChild(feedback);
                    }
                } else {
                    field.classList.remove('is-invalid');
                    const feedback = field.parentNode.querySelector('.invalid-feedback');
                    if (feedback) {
                        feedback.remove();
                    }
                }
            });
            
            // 密码确认验证
            const passwordField = form.querySelector('input[name="password"], input[name="new_password"]');
            const confirmField = form.querySelector('input[name="password2"], input[name="confirm_password"]');
            
            if (passwordField && confirmField && passwordField.value) {
                if (passwordField.value !== confirmField.value) {
                    confirmField.classList.add('is-invalid');
                    isValid = false;
                    
                    const feedback = document.createElement('div');
                    feedback.className = 'invalid-feedback';
                    feedback.textContent = '两次密码输入不一致';
                    
                    if (!confirmField.nextElementSibling || !confirmField.nextElementSibling.classList.contains('invalid-feedback')) {
                        confirmField.parentNode.appendChild(feedback);
                    }
                }
            }
            
            // 邮箱格式验证
            const emailField = form.querySelector('input[type="email"]');
            if (emailField && emailField.value) {
                const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
                if (!emailPattern.test(emailField.value)) {
                    emailField.classList.add('is-invalid');
                    isValid = false;
                    
                    const feedback = document.createElement('div');
                    feedback.className = 'invalid-feedback';
                    feedback.textContent = '请输入有效的邮箱地址';
                    
                    if (!emailField.nextElementSibling || !emailField.nextElementSibling.classList.contains('invalid-feedback')) {
                        emailField.parentNode.appendChild(feedback);
                    }
                }
            }
            
            // 密码长度验证
            if (passwordField && passwordField.value) {
                if (passwordField.value.length < 6) {
                    passwordField.classList.add('is-invalid');
                    isValid = false;
                    
                    const feedback = document.createElement('div');
                    feedback.className = 'invalid-feedback';
                    feedback.textContent = '密码长度至少6位';
                    
                    if (!passwordField.nextElementSibling || !passwordField.nextElementSibling.classList.contains('invalid-feedback')) {
                        passwordField.parentNode.appendChild(feedback);
                    }
                }
            }
            
            if (!isValid) {
                e.preventDefault();
                e.stopPropagation();
                
                // 滚动到第一个错误字段
                const firstError = form.querySelector('.is-invalid');
                if (firstError) {
                    firstError.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    firstError.focus();
                }
            }
        });
        
        // 输入时移除错误状态
        const inputs = form.querySelectorAll('input, select, textarea');
        inputs.forEach(input => {
            input.addEventListener('input', function() {
                this.classList.remove('is-invalid');
                const feedback = this.parentNode.querySelector('.invalid-feedback');
                if (feedback) {
                    feedback.remove();
                }
            });
        });
    });
}

// 数字输入格式化
function initNumberInputs() {
    const numberInputs = document.querySelectorAll('input[type="number"], input[name="amount"], input[name="price_per_hour"], input[name="power"]');
    
    numberInputs.forEach(input => {
        input.addEventListener('blur', function() {
            if (this.value && parseFloat(this.value) < 0) {
                this.value = Math.abs(parseFloat(this.value));
            }
        });
    });
}

// 异步操作按钮
function initAsyncButtons() {
    const asyncButtons = document.querySelectorAll('[data-async]');
    
    asyncButtons.forEach(button => {
        button.addEventListener('click', function(e) {
            e.preventDefault();
            
            const originalText = this.innerHTML;
            const loadingText = this.dataset.loadingText || '<span class="loading"></span> 处理中...';
            
            // 禁用按钮并显示加载状态
            this.disabled = true;
            this.innerHTML = loadingText;
            
            // 获取URL和方法
            const url = this.dataset.url || this.form?.action;
            const method = this.dataset.method || 'POST';
            
            if (url) {
                fetch(url, {
                    method: method,
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    credentials: 'same-origin'
                })
                .then(response => response.json())
                .then(data => {
                    if (data.success) {
                        showToast(data.message || '操作成功', 'success');
                        
                        if (data.redirect_url) {
                            setTimeout(() => {
                                window.location.href = data.redirect_url;
                            }, 1000);
                        } else {
                            setTimeout(() => {
                                window.location.reload();
                            }, 1000);
                        }
                    } else {
                        showToast(data.message || '操作失败', 'error');
                        this.disabled = false;
                        this.innerHTML = originalText;
                    }
                })
                .catch(error => {
                    console.error('Error:', error);
                    showToast('操作失败，请稍后重试', 'error');
                    this.disabled = false;
                    this.innerHTML = originalText;
                });
            }
        });
    });
}

// 显示提示消息
function showToast(message, type = 'info') {
    // 创建Toast容器
    let toastContainer = document.getElementById('toast-container');
    
    if (!toastContainer) {
        toastContainer = document.createElement('div');
        toastContainer.id = 'toast-container';
        toastContainer.style.cssText = `
            position: fixed;
            top: 20px;
            right: 20px;
            z-index: 9999;
        `;
        document.body.appendChild(toastContainer);
    }
    
    // 创建Toast
    const toast = document.createElement('div');
    const bgColor = {
        'success': 'bg-success',
        'error': 'bg-danger',
        'warning': 'bg-warning',
        'info': 'bg-info'
    }[type] || 'bg-info';
    
    toast.className = `${bgColor} text-white px-4 py-3 rounded mb-2 shadow`;
    toast.innerHTML = `
        <div class="d-flex align-items-center">
            <i class="bi bi-${type === 'success' ? 'check-circle' : type === 'error' ? 'exclamation-circle' : 'info-circle'} me-2"></i>
            <span>${message}</span>
        </div>
    `;
    
    toastContainer.appendChild(toast);
    
    // 显示动画
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(100px)';
    toast.style.transition = 'all 0.3s ease';
    
    requestAnimationFrame(() => {
        toast.style.opacity = '1';
        toast.style.transform = 'translateX(0)';
    });
    
    // 自动关闭
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(100px)';
        
        setTimeout(() => {
            if (toast.parentNode) {
                toast.parentNode.removeChild(toast);
            }
        }, 300);
    }, 3000);
}

// 确认对话框
function confirmDialog(message, onConfirm, onCancel) {
    const modal = document.createElement('div');
    modal.className = 'modal fade';
    modal.innerHTML = `
        <div class="modal-dialog modal-dialog-centered">
            <div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">确认操作</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body">
                    <p>${message}</p>
                </div>
                <div class="modal-footer">
                    <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">取消</button>
                    <button type="button" class="btn btn-primary" id="confirm-btn">确认</button>
                </div>
            </div>
        </div>
    `;
    
    document.body.appendChild(modal);
    
    const bsModal = new bootstrap.Modal(modal);
    bsModal.show();
    
    // 确认按钮
    const confirmBtn = modal.querySelector('#confirm-btn');
    confirmBtn.addEventListener('click', () => {
        bsModal.hide();
        if (typeof onConfirm === 'function') {
            onConfirm();
        }
    });
    
    // 模态框关闭后清理
    modal.addEventListener('hidden.bs.modal', () => {
        if (typeof onCancel === 'function') {
            onCancel();
        }
        modal.remove();
    });
}

// 格式化货币
function formatCurrency(amount) {
    return '¥' + parseFloat(amount).toFixed(2);
}

// 格式化日期
function formatDate(date) {
    const d = new Date(date);
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    const hours = String(d.getHours()).padStart(2, '0');
    const minutes = String(d.getMinutes()).padStart(2, '0');
    
    return `${year}-${month}-${day} ${hours}:${minutes}`;
}

// 获取URL参数
function getUrlParam(name) {
    const urlParams = new URLSearchParams(window.location.search);
    return urlParams.get(name);
}

// 复制到剪贴板
function copyToClipboard(text) {
    navigator.clipboard.writeText(text).then(() => {
        showToast('已复制到剪贴板', 'success');
    }).catch(() => {
        showToast('复制失败', 'error');
    });
}

// 防抖函数
function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}

// 节流函数
function throttle(func, limit) {
    let inThrottle;
    return function(...args) {
        if (!inThrottle) {
            func.apply(this, args);
            inThrottle = true;
            setTimeout(() => inThrottle = false, limit);
        }
    };
}

// 导出供外部使用
window.ChargingStationApp = {
    showToast,
    confirmDialog,
    formatCurrency,
    formatDate,
    getUrlParam,
    copyToClipboard,
    debounce,
    throttle
};
