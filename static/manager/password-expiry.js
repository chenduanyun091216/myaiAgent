let requiredPasswordUser = null;

function showRequiredPasswordChange(user) {
  if (requiredPasswordUser?.username === user.username && !$('passwordChangeView').classList.contains('hidden')) return;
  requiredPasswordUser = user;
  $('modal')?.classList.add('hidden');
  $('loginView').style.display = 'none';
  $('registerView').classList.add('hidden');
  $('shell').style.display = 'none';
  $('passwordChangeView').classList.remove('hidden');
  $('passwordChangeView').style.display = 'grid';
  $('requiredPasswordMessage').textContent = '';
  $('requiredPasswordForm').reset();
  $('requiredPasswordForm').querySelector('[name="current_password"]').focus();
}

async function maybeWarnPasswordExpiry(user) {
  if (user.password_days_remaining > 0 && user.password_days_remaining <= 7) {
    const prompt = modal('密码即将到期', `密码将在${user.password_days_remaining}天后到期，是否现在修改？`, {confirm: true});
    $('modalOk').textContent = '立即修改';
    if (await prompt) resetUserPassword(user.username);
  }
}

$('requiredPasswordForm').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = Object.fromEntries(new FormData(form));
  const message = $('requiredPasswordMessage');
  if (values.password !== values.password_confirm) {
    message.textContent = '两次新密码不一致';
    return;
  }
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await api(`/myai/apijson/manager/users/${encodeURIComponent(requiredPasswordUser.username)}`, {
      method: 'PUT',
      body: JSON.stringify({
        credentials: await encryptManagerCredentials(requiredPasswordUser.username, values.password, values.password_confirm),
        current_credentials: await encryptManagerCredentials(requiredPasswordUser.username, values.current_password),
      }),
    });
    const data = await api('/myai/apijson/manager/me');
    requiredPasswordUser = null;
    $('passwordChangeView').classList.add('hidden');
    $('passwordChangeView').style.display = '';
    await showShell(data.user);
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

$('requiredPasswordLogout').onclick = async () => {
  try { await api('/myai/apijson/manager/logout', {method: 'POST'}); } finally {
    requiredPasswordUser = null;
    window.JxaiResponseCrypto.clearKey();
    managerCurrentUser = null;
    showLogin();
  }
};
