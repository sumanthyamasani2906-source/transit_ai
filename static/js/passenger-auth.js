(() => {
    const form = document.getElementById('passenger-auth-form');
    const logoutButton = document.getElementById('passenger-logout');

    if (form) {
        const loginTab = document.getElementById('passenger-login-tab');
        const registerTab = document.getElementById('passenger-register-tab');
        const confirmationWrap = document.getElementById('passenger-password-confirmation-wrap');
        const passwordInput = document.getElementById('passenger-password');
        const confirmationInput = document.getElementById('passenger-password-confirmation');
        const submitButton = document.getElementById('passenger-auth-submit');
        const message = document.getElementById('passenger-auth-message');
        let mode = 'login';

        const showMessage = (text, isError = false) => {
            message.textContent = text;
            message.className = `rounded-lg p-3 text-sm ${isError ? 'bg-red-50 text-red-700' : 'bg-green-50 text-green-700'}`;
        };

        const setMode = (nextMode) => {
            mode = nextMode;
            const registering = mode === 'register';
            loginTab.setAttribute('aria-selected', String(!registering));
            registerTab.setAttribute('aria-selected', String(registering));
            loginTab.className = `rounded-lg px-4 py-2 font-semibold ${registering ? 'bg-gray-100 text-gray-700' : 'bg-blue-700 text-white'}`;
            registerTab.className = `rounded-lg px-4 py-2 font-semibold ${registering ? 'bg-blue-700 text-white' : 'bg-gray-100 text-gray-700'}`;
            confirmationWrap.classList.toggle('hidden', !registering);
            confirmationInput.required = registering;
            passwordInput.autocomplete = registering ? 'new-password' : 'current-password';
            submitButton.textContent = registering ? 'Create account' : 'Sign in';
            message.classList.add('hidden');
            message.textContent = '';
        };

        loginTab.addEventListener('click', () => setMode('login'));
        registerTab.addEventListener('click', () => setMode('register'));

        form.addEventListener('submit', async (event) => {
            event.preventDefault();
            if (mode === 'register' && passwordInput.value !== confirmationInput.value) {
                showMessage('Passwords do not match.', true);
                return;
            }

            submitButton.disabled = true;
            submitButton.textContent = mode === 'register' ? 'Creating account…' : 'Signing in…';
            try {
                const payload = {
                    email: document.getElementById('passenger-email').value,
                    password: passwordInput.value,
                };
                if (mode === 'register') payload.passwordConfirmation = confirmationInput.value;

                const response = await fetch(`/api/passenger/${mode}`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                });
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || 'The request could not be completed.');
                if (result.authenticated) {
                    window.location.reload();
                    return;
                }
                setMode('login');
                showMessage(result.message || 'Check your email for next steps.');
            } catch (error) {
                showMessage(error.message || 'Could not contact the sign-in service.', true);
            } finally {
                submitButton.disabled = false;
                submitButton.textContent = mode === 'register' ? 'Create account' : 'Sign in';
            }
        });
    }

    if (logoutButton) {
        logoutButton.addEventListener('click', async () => {
            logoutButton.disabled = true;
            try {
                const response = await fetch('/api/passenger/logout', { method: 'POST' });
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || 'Could not sign out.');
                window.location.reload();
            } catch (error) {
                window.alert(error.message || 'Could not contact the sign-in service.');
                logoutButton.disabled = false;
            }
        });
    }
})();
