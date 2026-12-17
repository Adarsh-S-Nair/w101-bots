let backend
let icons = {}
const send = (name, value = null) => backend.command(name, JSON.stringify(value))
export function connect(set, savePhotos) {
  new QWebChannel(qt.webChannelTransport, (channel) => {
    backend = channel.objects.launcher
    backend.icons.connect((s) => {
      icons = JSON.parse(s)
    })
    backend.portraits.connect((s) => savePhotos(JSON.parse(s)))
    backend.changed.connect((s) => set(JSON.parse(s)))
    backend.connectUI()
  })
}
export { backend, icons, send }
