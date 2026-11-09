const form = document.getElementById('register-form');
const redirectButton = document.getElementById('redirect-button');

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

    // try {
    //     const response = await axios.post('/register', data);
    //     let countdown = 5;

    //     document.getElementById('message').innerText =
    //         `${response.data.message} ${countdown} 秒后将跳转到登录页面。`;
    //     document.getElementById('message').className = 'alert alert-success';
    //     redirectButton.style.display = 'block'; // 显示立即跳转按钮  

    //     const interval = setInterval(() => {
    //         countdown--;
    //         document.getElementById('message').innerText =
    //             `${response.data.message} ${countdown} 秒后将跳转到登录页面。`;

    //         if (countdown <= 0) {
    //             clearInterval(interval);
    //             window.location.href = '/login';
    //         }
    //     }, 1000);

    //     redirectButton.onclick = () => {
    //         clearInterval(interval);
    //         window.location.href = '/login'; // 立即跳转  
    //     };

    // } catch (error) {
    //     document.getElementById('message').innerText = error.response.data.error;
    //     document.getElementById('message').className = 'alert alert-danger';
    // }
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
