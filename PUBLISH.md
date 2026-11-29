# Publish DeviceGlance

DeviceGlance is a static Progressive Web App. It needs an HTTPS host to install and
work offline; opening files from Terminal or `localhost` does not publish it.

## Publish free with GitHub Pages

1. Create a **public** repository on GitHub.
2. Upload the contents of this folder to the repository root, including the
   hidden `.github/workflows/deploy-pages.yml` file.
3. In the repository, open **Settings → Pages** and set the source to **GitHub
   Actions**.
4. Push to the `main` branch, or run **Actions → Deploy DeviceGlance → Run
   workflow**.
5. After the workflow succeeds, GitHub Pages shows the public HTTPS address in
   **Settings → Pages**. It normally looks like
   `https://YOUR-USERNAME.github.io/REPOSITORY-NAME/`.

The workflow in `.github/workflows/deploy-pages.yml` publishes the static files
automatically. The app uses relative paths, so it works from a project Pages
address as well as a custom domain.

## Install on each device

Open the public HTTPS address in that device's browser and choose **Install
app** or **Add to Home Screen**. iPhone and iPad installation is through Safari's
Share menu. Android, desktop Chrome/Edge, and other supported browsers use their
browser install menu.

The website shows information a browser allows it to see. System-wide CPU/RAM,
disk usage, and private Wi-Fi IP addresses require the separate diagnostic;
web browsers intentionally restrict access to those details.
