function getUsername() {
    fetch('/get_user', {
        method: 'GET',
    })
        .then(response => response.json())
        .then(data => {
            if (data.username) {
                const username = data.username; // 假设返回的 JSON 中有 username 字段  
                document.getElementById('welcome-user').innerText = `Welcome, ${username}!`;
            } else {
                alert('Submission failed: ' + (data.error || 'Unknown error'));
            }
        });
}

// 页面加载时调用函数以获取用户名  
document.addEventListener('DOMContentLoaded', function () {
    getUsername();
});