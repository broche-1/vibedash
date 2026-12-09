for (const input of document.querySelectorAll('[data-app-file]')) {
  let readSequence = 0;
  input.addEventListener('change', async () => {
    const sequence = ++readSequence;
    const form = input.closest('form');
    const source = form.querySelector('[data-app-source]');
    const feedback = form.querySelector('[data-app-feedback]');
    const submit = form.querySelector('button');
    const file = input.files[0];
    submit.disabled = false;
    if (!file) return;
    if (file.size > 1024 * 1024) {
      input.value = '';
      source.value = '';
      feedback.textContent = 'Choose a self-contained HTML file up to 1 MiB.';
      return;
    }
    submit.disabled = true;
    source.value = '';
    try {
      const html = await file.text();
      if (sequence !== readSequence) return;
      source.value = html;
      feedback.textContent = 'File loaded. Upload to check the package and open a private preview.';
    } catch {
      if (sequence !== readSequence) return;
      source.value = '';
      feedback.textContent = 'Could not read the file. Choose it again or paste its HTML below.';
    } finally {
      if (sequence === readSequence) submit.disabled = false;
    }
  });
}
