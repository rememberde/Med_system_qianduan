// local-app/static/js/script_register.js

// 使用 IIFE (立即执行函数) 封装作用域，防止全局变量(form, redirectButton)污染
(function() {
    const form = document.getElementById('register-form');
    const redirectButton = document.getElementById('redirect-button');

    // 增加 DOM 存在性校验，防止在非注册页面引入此脚本时报错
    if (!form) return; 

    form.addEventListener('submit', async (event) => {
        event.preventDefault();

        const username = document.getElementById('username').value;
        const password = document.getElementById('password').value;
        const role = document.querySelector('input[name="role"]:checked')?.value || 'submitter';

        const data = {
            username,
            password,
            role
        };

        try {
            const response = await axios.post('/register', data);

            // 显示等待审核的消息  
            document.getElementById('message').innerText = "注册信息提交成功! 等待管理员审核。";
            document.getElementById('message').className = 'alert alert-success';
            // redirectButton.style.display = 'none'; // 隐藏立即跳转按钮  

            // 这里可以选择跳转或不跳转，具体需求决定  
            // window.location.href = '/login'; // 如果需要自动跳转  

        } catch (error) {
            const errorMessage = error.response?.data?.error || error.message || '注册失败，请稍后重试';
            document.getElementById('message').innerText = errorMessage;
            document.getElementById('message').className = 'alert alert-danger';
        }
    });
})();