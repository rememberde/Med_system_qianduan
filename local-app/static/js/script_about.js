// local-app/static/js/script_about.js

// 封装作用域，防止 getUsername 函数名在全局冲突
(function() {
    function getUsername() {
        fetch('/get_user', {
            method: 'GET',
        })
            .then(response => response.json())
            .then(data => {
                const welcomeEl = document.getElementById('welcome-user');
                // 增加 DOM 校验
                if (!welcomeEl) return;

                if (data.username) {
                    const username = data.username; // 假设返回的 JSON 中有 username 字段  
                    welcomeEl.innerText = `Welcome, ${username}!`;
                } else {
                    alert('Submission failed: ' + (data.error || 'Unknown error'));
                }
            })
            // 补充一个基础的 catch 捕获网络异常
            .catch(error => {
                console.error("Failed to fetch user:", error);
            });
    }

    // 页面加载时调用函数以获取用户名  
    document.addEventListener('DOMContentLoaded', function () {
        getUsername();
    });
})();