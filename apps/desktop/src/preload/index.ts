/** Preload: exposes the small, typed bridge (engine info/restart, pairing, launch settings, system info, relaunch, open paths) to the renderer via contextBridge. */
import { contextBridge, ipcRenderer } from "electron";
import { IPC, type EngineInfo, type LlaBridge } from "../shared/ipc.js";

const bridge: LlaBridge = {
  getEngineInfo: () => ipcRenderer.invoke(IPC.engineInfo),
  onEngineInfo(cb) {
    const h = (_e: unknown, info: EngineInfo) => cb(info);
    ipcRenderer.on(IPC.engineInfoEvent, h);
    return () => ipcRenderer.removeListener(IPC.engineInfoEvent, h);
  },
  restartEngine: () => ipcRenderer.invoke(IPC.engineRestart),
  pair: (code) => ipcRenderer.invoke(IPC.pair, code),
  getLaunchSettings: () => ipcRenderer.invoke(IPC.getLaunch),
  setLaunchSettings: (s) => ipcRenderer.invoke(IPC.setLaunch, s),
  getSystemInfo: () => ipcRenderer.invoke(IPC.system),
  relaunch: () => ipcRenderer.invoke(IPC.relaunch),
  openPaths: (opts) => ipcRenderer.invoke(IPC.openPaths, opts),
  getBrowserLink: () => ipcRenderer.invoke(IPC.browserLink),
  installBrowserLink: (id) => ipcRenderer.invoke(IPC.browserLinkInstall, id),
};

contextBridge.exposeInMainWorld("lla", bridge);
