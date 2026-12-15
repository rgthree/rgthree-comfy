export enum LogLevel {
  IMPORTANT = 1,
  ERROR,
  WARN,
  INFO,
  DEBUG,
  DEV,
}

type ConsoleLogFns = "log" | "error" | "warn" | "debug" | "info";
const LogLevelToMethod: {[key in LogLevel]: ConsoleLogFns} = {
  [LogLevel.IMPORTANT]: "log",
  [LogLevel.ERROR]: "error",
  [LogLevel.WARN]: "warn",
  [LogLevel.INFO]: "info",
  [LogLevel.DEBUG]: "log",
  [LogLevel.DEV]: "log",
};
const LogLevelToCSS: {[key in LogLevel]: string} = {
  [LogLevel.IMPORTANT]: "font-weight: bold; color: blue;",
  [LogLevel.ERROR]: "",
  [LogLevel.WARN]: "",
  [LogLevel.INFO]: "font-style: italic; color: blue;",
  [LogLevel.DEBUG]: "font-style: italic; color: #444;",
  [LogLevel.DEV]: "color: #004b68;",
};

/**
 * A log session, with the name as the prefix. A new session will stack prefixes.
 *
 * This is not exported, callers should use the exported LOGGER singleton, or build a new session
 * from that.
 */
class LogSession {
  readonly logsCache: {[key: string]: {lastShownTime: number}} = {};
  private mutes = new Set<string>();
  private maxLogLevel: LogLevel = LogLevel.ERROR;

  constructor(
    readonly name?: string,
    readonly parentSession: LogSession | null = null,
  ) {}

  /**
   * Returns the console log method to use and the arguments to pass so the call site can log from
   * there. This extra work at the call site allows for easier debugging in the dev console.
   *
   *     const [logMethod, logArgs] = logger.logParts(LogLevel.DEBUG, message, ...args);
   *     console[logMethod]?.(...logArgs);
   */
  logParts(level: LogLevel, message?: string, ...args: any[]): [ConsoleLogFns, any[]] {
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
    return ["none" as "info", []];
  }

  logPartsOnceForTime(
    level: LogLevel,
    time: number,
    message?: string,
    ...args: any[]
  ): [ConsoleLogFns, any[]] {
    message = `${this.name || ""}${message ? " " + message : ""}`;
    const cacheKey = `${level}:${message}`;
    const cacheEntry = this.logsCache[cacheKey];
    const now = +new Date();
    if (cacheEntry && cacheEntry.lastShownTime + time > now) {
      return ["none" as "info", []];
    }
    const parts = this.logParts(level, message, ...args);
    if (console[parts[0]]) {
      this.logsCache[cacheKey] = this.logsCache[cacheKey] || ({} as {lastShownTime: number});
      this.logsCache[cacheKey]!.lastShownTime = now;
    }
    return parts;
  }

  log(level: LogLevel, message: string, ...args: any[]) {
    const [n, v] = this.logParts(level, message, ...args);
    console[n]?.(...v);
  }

  debugParts(message?: string, ...args: any[]) {
    return this.logParts(LogLevel.DEBUG, message, ...args);
  }

  infoParts(message?: string, ...args: any[]) {
    return this.logParts(LogLevel.INFO, message, ...args);
  }

  warnParts(message?: string, ...args: any[]) {
    return this.logParts(LogLevel.WARN, message, ...args);
  }

  errorParts(message?: string, ...args: any[]) {
    return this.logParts(LogLevel.ERROR, message, ...args);
  }

  newSession(name?: string) {
    return new LogSession(name, this);
  }

  setMaxLogLevel(level?: LogLevel) {
    this.maxLogLevel = level || LogLevel.ERROR;
  }

  /** Mutes a string by checking if it's included in the message for this and any child session. */
  mute(match: string) {
    this.mutes.add(match);
  }

  /** Unmutes a string in the mutes list. */
  unmute(match: string) {
    this.mutes.delete(match);
  }
}

/** A global console log session for rgthree. */
export const LOGGER = new LogSession("[rgthree]");
