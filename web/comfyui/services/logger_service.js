export var LogLevel;
(function (LogLevel) {
    LogLevel[LogLevel["IMPORTANT"] = 1] = "IMPORTANT";
    LogLevel[LogLevel["ERROR"] = 2] = "ERROR";
    LogLevel[LogLevel["WARN"] = 3] = "WARN";
    LogLevel[LogLevel["INFO"] = 4] = "INFO";
    LogLevel[LogLevel["DEBUG"] = 5] = "DEBUG";
    LogLevel[LogLevel["DEV"] = 6] = "DEV";
})(LogLevel || (LogLevel = {}));
const LogLevelToMethod = {
    [LogLevel.IMPORTANT]: "log",
    [LogLevel.ERROR]: "error",
    [LogLevel.WARN]: "warn",
    [LogLevel.INFO]: "info",
    [LogLevel.DEBUG]: "log",
    [LogLevel.DEV]: "log",
};
const LogLevelToCSS = {
    [LogLevel.IMPORTANT]: "font-weight: bold; color: blue;",
    [LogLevel.ERROR]: "",
    [LogLevel.WARN]: "",
    [LogLevel.INFO]: "font-style: italic; color: blue;",
    [LogLevel.DEBUG]: "font-style: italic; color: #444;",
    [LogLevel.DEV]: "color: #004b68;",
};
class LogSession {
    constructor(name, parentSession = null) {
        this.name = name;
        this.parentSession = parentSession;
        this.logsCache = {};
        this.mutes = new Set();
        this.maxLogLevel = LogLevel.ERROR;
    }
    logParts(level, message, ...args) {
        let msg = `${this.name || ""}${message ? " " + message : ""}`;
        if (this.parentSession) {
            return this.parentSession.logParts(level, msg, ...args);
        }
        if (level <= this.maxLogLevel) {
            const css = LogLevelToCSS[level] || "";
            if (level === LogLevel.DEV) {
                msg = `🔧 ${msg}`;
            }
            if (![...this.mutes].some((m) => msg.includes(m))) {
                return [LogLevelToMethod[level], [`%c${msg}`, css, ...args]];
            }
        }
        return ["none", []];
    }
    logPartsOnceForTime(level, time, message, ...args) {
        message = `${this.name || ""}${message ? " " + message : ""}`;
        const cacheKey = `${level}:${message}`;
        const cacheEntry = this.logsCache[cacheKey];
        const now = +new Date();
        if (cacheEntry && cacheEntry.lastShownTime + time > now) {
            return ["none", []];
        }
        const parts = this.logParts(level, message, ...args);
        if (console[parts[0]]) {
            this.logsCache[cacheKey] = this.logsCache[cacheKey] || {};
            this.logsCache[cacheKey].lastShownTime = now;
        }
        return parts;
    }
    log(level, message, ...args) {
        var _a;
        const [n, v] = this.logParts(level, message, ...args);
        (_a = console[n]) === null || _a === void 0 ? void 0 : _a.call(console, ...v);
    }
    debugParts(message, ...args) {
        return this.logParts(LogLevel.DEBUG, message, ...args);
    }
    infoParts(message, ...args) {
        return this.logParts(LogLevel.INFO, message, ...args);
    }
    warnParts(message, ...args) {
        return this.logParts(LogLevel.WARN, message, ...args);
    }
    errorParts(message, ...args) {
        return this.logParts(LogLevel.ERROR, message, ...args);
    }
    newSession(name) {
        return new LogSession(name, this);
    }
    setMaxLogLevel(level) {
        this.maxLogLevel = level || LogLevel.ERROR;
    }
    mute(match) {
        this.mutes.add(match);
    }
    unmute(match) {
        this.mutes.delete(match);
    }
}
export const LOGGER = new LogSession("[rgthree]");
