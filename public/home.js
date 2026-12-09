const previews = {
  family: { scene: 'family-scene', photo: 'family-scene.webp', screen: '/showcase/family-screen.webp', alt: 'A tablet on a kitchen counter', screenAlt: 'An example family board with a schedule, dinner, and reminders' },
  arcade: { scene: 'family-scene', photo: 'family-scene.webp', screen: '/showcase/arcade-screen.svg', alt: 'A tablet on a kitchen counter', screenAlt: 'Dinosaur Breakfast, a shape-matching game for young children' },
  portrait: { scene: 'ted-scene', photo: 'ted-scene.webp', screen: '/demos/ted/poster.jpg', alt: 'A tablet in a cozy home library', screenAlt: 'Ted’s firelit living portrait preview' },
  mountain: { scene: 'loon-scene', photo: 'loon-scene.webp', screen: '/showcase/loon-screen.webp', alt: 'A tablet in a snowy ski lodge', screenAlt: 'An illustrative Loon Mountain trail report' }
};
document.querySelectorAll('[data-scene]').forEach(button => {
  button.addEventListener('click', () => {
    const preview = previews[button.dataset.scene];
    document.getElementById('hero-scene').className = `scene ${preview.scene}`;
    const photo = document.getElementById('hero-photo');
    const screen = document.getElementById('hero-screen');
    photo.src = `/showcase/${preview.photo}`;
    photo.alt = preview.alt;
    screen.src = preview.screen;
    screen.alt = preview.screenAlt;
    document.querySelectorAll('[data-scene]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
  });
});
