/**
 * NBT 编解码库（浏览器可直接调用，单文件、无依赖、无动态 import）
 * =====================================================================
 * 支持三种字节序：
 *   "big"            —— Java 版（大端）
 *   "little"         —— 基岩版（小端）
 *   "little-varint"  —— 基岩版网络 NBT（小端 + VarInt）
 *
 * 提供的 API：
 *   read(data, options)       -> Promise<{ name, value, endian, length }>   支持 gzip/deflate 自动解压
 *   write(value, options)     -> Promise<Uint8Array>                        支持 gzip/deflate 压缩
 *   parse(data, options)      -> { name, value, endian, length }            同步、不处理压缩
 *   serialize(value, options) -> Uint8Array                                 同步、不处理压缩
 *
 * 常用选项：
 *   endian       "big" | "little" | "little-varint"；不传时 parse/read 会依次尝试（自动探测）
 *   rootName     根标签名，默认 ""；传 false 表示数据里没有根名字段
 *   compression  read/write 用："gzip" | "deflate" | "deflate-raw" | null；不传则自动识别
 *
 * JS 值 ↔ 标签类型对应（写入时按类型反推标签）：
 *   Int8/Int16/Int32/Float32 包装类 -> BYTE/SHORT/INT/FLOAT
 *   bigint -> LONG      number -> DOUBLE      string -> STRING
 *   Int8Array -> BYTE_ARRAY    Int32Array -> INT_ARRAY    BigInt64Array -> LONG_ARRAY
 *   Array -> LIST（元素类型记在 TAG_TYPE 上，没有则按第一个元素推断）
 *   普通对象 -> COMPOUND
 * =====================================================================
 */

export const TAG = Object.freeze({
    END: 0,
    BYTE: 1,
    SHORT: 2,
    INT: 3,
    LONG: 4,
    FLOAT: 5,
    DOUBLE: 6,
    BYTE_ARRAY: 7,
    STRING: 8,
    LIST: 9,
    COMPOUND: 10,
    INT_ARRAY: 11,
    LONG_ARRAY: 12
})

const TAG_NAMES = ['END', 'BYTE', 'SHORT', 'INT', 'LONG', 'FLOAT', 'DOUBLE',
    'BYTE_ARRAY', 'STRING', 'LIST', 'COMPOUND', 'INT_ARRAY', 'LONG_ARRAY']

/** 列表元素类型：写在数组上，避免空列表/混合数字列表丢失类型 */
export const TAG_TYPE = Symbol('nbt.listType')

/* ───────────────────────── 数字包装类 ───────────────────────── */

export class Int8 extends Number {
    constructor(value) { super((value << 24) >> 24) }
    get [Symbol.toStringTag]() { return 'Int8' }
}

export class Int16 extends Number {
    constructor(value) { super((value << 16) >> 16) }
    get [Symbol.toStringTag]() { return 'Int16' }
}

export class Int32 extends Number {
    constructor(value) { super(value | 0) }
    get [Symbol.toStringTag]() { return 'Int32' }
}

export class Float32 extends Number {
    constructor(value) { super(Math.fround(value)) }
    get [Symbol.toStringTag]() { return 'Float32' }
}

/* ───────────────────────── 输入归一化 ───────────────────────── */

const TEXT_ENCODER = new TextEncoder()
const TEXT_DECODER = new TextDecoder('utf-8')

function toBytes(source) {
    if (source instanceof Uint8Array) return source
    if (source instanceof ArrayBuffer) return new Uint8Array(source)
    if (ArrayBuffer.isView(source)) return new Uint8Array(source.buffer, source.byteOffset, source.byteLength)
    throw new TypeError('NBT 数据需要 Uint8Array / ArrayBuffer / DataView')
}

/* ───────────────────────── 读 ───────────────────────── */

class Reader {

    constructor(bytes, endian) {
        this.data = bytes
        this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
        this.offset = 0
        this.little = endian !== 'big'
        this.varint = endian === 'little-varint'
    }

    need(size) {
        if (this.offset + size > this.data.byteLength) {
            throw new Error('NBT 数据不完整：偏移 ' + this.offset + ' 处还需要 ' + size + ' 字节')
        }
    }

    u8() { this.need(1); return this.data[this.offset++] }
    i8() { this.need(1); const v = this.view.getInt8(this.offset); this.offset += 1; return v }
    u16() { this.need(2); const v = this.view.getUint16(this.offset, this.little); this.offset += 2; return v }
    i16() { this.need(2); const v = this.view.getInt16(this.offset, this.little); this.offset += 2; return v }
    i32() { this.need(4); const v = this.view.getInt32(this.offset, this.little); this.offset += 4; return v }
    i64() { this.need(8); const v = this.view.getBigInt64(this.offset, this.little); this.offset += 8; return v }
    f32() { this.need(4); const v = this.view.getFloat32(this.offset, this.little); this.offset += 4; return v }
    f64() { this.need(8); const v = this.view.getFloat64(this.offset, this.little); this.offset += 8; return v }

    bytes(size) {
        this.need(size)
        const out = this.data.subarray(this.offset, this.offset + size)
        this.offset += size
        return out
    }

    string() {
        const length = this.varint ? this.varInt(false) : this.u16()
        this.need(length)
        const value = TEXT_DECODER.decode(this.data.subarray(this.offset, this.offset + length))
        this.offset += length
        return value
    }

    /** VarInt（signedZigzag=true 时按 zigzag 还原） */
    varInt(signedZigzag = true) {
        let result = 0
        let shift = 0
        let byte
        do {
            this.need(1)
            byte = this.data[this.offset++]
            result |= (byte & 0x7F) << shift
            shift += 7
            if (shift > 35) throw new Error('VarInt 过长，偏移 ' + this.offset)
        } while (byte & 0x80)
        return signedZigzag ? ((result >>> 1) ^ -(result & 1)) : (result >>> 0)
    }

    varLong(signedZigzag = true) {
        let result = 0n
        let shift = 0n
        let byte
        do {
            this.need(1)
            byte = this.data[this.offset++]
            result |= BigInt(byte & 0x7F) << shift
            shift += 7n
            if (shift > 70n) throw new Error('VarLong 过长，偏移 ' + this.offset)
        } while (byte & 0x80)
        return signedZigzag ? ((result >> 1n) ^ -(result & 1n)) : result
    }
}

function readTag(reader, type) {
    switch (type) {
        case TAG.BYTE: return new Int8(reader.i8())
        case TAG.SHORT: return new Int16(reader.i16())
        case TAG.INT: return reader.varint ? new Int32(reader.varInt()) : new Int32(reader.i32())
        case TAG.LONG: return reader.varint ? reader.varLong() : reader.i64()
        case TAG.FLOAT: return new Float32(reader.f32())
        case TAG.DOUBLE: return reader.f64()
        case TAG.STRING: return reader.string()
        case TAG.BYTE_ARRAY: {
            const length = reader.varint ? reader.varInt() : reader.i32()
            const source = reader.bytes(length)
            return new Int8Array(source.slice())
        }
        case TAG.INT_ARRAY: {
            const length = reader.varint ? reader.varInt() : reader.i32()
            const out = new Int32Array(length)
            for (let i = 0; i < length; i += 1) out[i] = reader.varint ? reader.varInt() : reader.i32()
            return out
        }
        case TAG.LONG_ARRAY: {
            const length = reader.varint ? reader.varInt() : reader.i32()
            const out = new BigInt64Array(length)
            for (let i = 0; i < length; i += 1) out[i] = reader.varint ? reader.varLong() : reader.i64()
            return out
        }
        case TAG.LIST: {
            const elementType = reader.u8()
            const length = reader.varint ? reader.varInt() : reader.i32()
            const out = []
            Object.defineProperty(out, TAG_TYPE, { value: elementType, writable: true, configurable: true, enumerable: false })
            for (let i = 0; i < length; i += 1) out.push(readTag(reader, elementType))
            return out
        }
        case TAG.COMPOUND: {
            const out = {}
            while (true) {
                const entryType = reader.u8()
                if (entryType === TAG.END) break
                if (entryType > 12) throw new Error('未知标签类型 ' + entryType + '，偏移 ' + reader.offset)
                const name = reader.string()
                const value = readTag(reader, entryType)
                if (name === '__proto__') Object.defineProperty(out, name, { value, enumerable: true, writable: true, configurable: true })
                else out[name] = value
            }
            return out
        }
        case TAG.END: throw new Error('遇到意外的 TAG_End，偏移 ' + reader.offset)
        default: throw new Error('未知标签类型 ' + type + '，偏移 ' + reader.offset)
    }
}

function parseWith(data, endian, options) {
    const reader = new Reader(data, endian)
    const type = reader.u8()
    if (type !== TAG.COMPOUND && type !== TAG.LIST) {
        throw new Error('根标签必须是 Compound 或 List，实际是 ' + (TAG_NAMES[type] ?? type))
    }
    const name = options.rootName === false ? null : reader.string()
    const value = readTag(reader, type)
    if (options.strict !== false && reader.offset !== data.byteLength) {
        throw new Error('末尾还有 ' + (data.byteLength - reader.offset) + ' 字节未读取')
    }
    return { name, value, endian, length: reader.offset }
}

/**
 * 同步解析 NBT（不处理压缩）。
 * 不传 endian 时依次尝试 big / little / little-varint。
 */
export function parse(source, options = {}) {
    const data = toBytes(source)
    if (options.endian) {
        if (options.endian !== 'big' && options.endian !== 'little' && options.endian !== 'little-varint') {
            throw new TypeError('endian 只能是 "big" / "little" / "little-varint"')
        }
        return parseWith(data, options.endian, options)
    }
    let firstError
    for (const candidate of ['big', 'little', 'little-varint']) {
        try {
            return parseWith(data, candidate, options)
        } catch (error) {
            if (!firstError) firstError = error
        }
    }
    throw firstError
}

/* ───────────────────────── 写 ───────────────────────── */

class Writer {

    constructor(endian) {
        this.buffer = new Uint8Array(1024)
        this.view = new DataView(this.buffer.buffer)
        this.offset = 0
        this.little = endian !== 'big'
        this.varint = endian === 'little-varint'
    }

    ensure(size) {
        if (this.offset + size <= this.buffer.byteLength) return
        let capacity = this.buffer.byteLength
        while (capacity < this.offset + size) capacity *= 2
        const next = new Uint8Array(capacity)
        next.set(this.buffer)
        this.buffer = next
        this.view = new DataView(next.buffer)
    }

    u8(value) { this.ensure(1); this.buffer[this.offset++] = value & 0xFF }
    i8(value) { this.ensure(1); this.view.setInt8(this.offset, value); this.offset += 1 }
    u16(value) { this.ensure(2); this.view.setUint16(this.offset, value, this.little); this.offset += 2 }
    i16(value) { this.ensure(2); this.view.setInt16(this.offset, value, this.little); this.offset += 2 }
    i32(value) { this.ensure(4); this.view.setInt32(this.offset, value, this.little); this.offset += 4 }
    i64(value) { this.ensure(8); this.view.setBigInt64(this.offset, BigInt(value), this.little); this.offset += 8 }
    f32(value) { this.ensure(4); this.view.setFloat32(this.offset, value, this.little); this.offset += 4 }
    f64(value) { this.ensure(8); this.view.setFloat64(this.offset, value, this.little); this.offset += 8 }

    bytes(source) {
        this.ensure(source.byteLength)
        this.buffer.set(source, this.offset)
        this.offset += source.byteLength
    }

    string(value) {
        const encoded = TEXT_ENCODER.encode(value)
        if (this.varint) this.varInt(encoded.byteLength, false)
        else this.u16(encoded.byteLength)
        this.bytes(encoded)
    }

    varInt(value, signedZigzag = true) {
        let target = signedZigzag ? ((value << 1) ^ (value >> 31)) : (value >>> 0)
        target >>>= 0
        while (true) {
            const byte = target & 0x7F
            target >>>= 7
            if (target === 0) { this.u8(byte); return }
            this.u8(byte | 0x80)
        }
    }

    varLong(value, signedZigzag = true) {
        let target = signedZigzag ? ((value << 1n) ^ (value >> 63n)) : BigInt(value)
        target &= 0xFFFFFFFFFFFFFFFFn
        while (true) {
            const byte = Number(target & 0x7Fn)
            target >>= 7n
            if (target === 0n) { this.u8(byte); return }
            this.u8(byte | 0x80)
        }
    }

    result() { return this.buffer.slice(0, this.offset) }
}

function detectType(value) {
    if (value instanceof Int8) return TAG.BYTE
    if (value instanceof Int16) return TAG.SHORT
    if (value instanceof Int32) return TAG.INT
    if (value instanceof Float32) return TAG.FLOAT
    if (typeof value === 'bigint') return TAG.LONG
    if (typeof value === 'number') return TAG.DOUBLE
    if (typeof value === 'string') return TAG.STRING
    if (value instanceof Int8Array) return TAG.BYTE_ARRAY
    if (value instanceof Int32Array) return TAG.INT_ARRAY
    if (value instanceof BigInt64Array) return TAG.LONG_ARRAY
    if (Array.isArray(value)) return TAG.LIST
    if (value && typeof value === 'object') return TAG.COMPOUND
    throw new TypeError('无法识别的 NBT 值：' + Object.prototype.toString.call(value))
}

function writeTag(writer, type, value) {
    switch (type) {
        case TAG.BYTE: writer.i8(Number(value)); return
        case TAG.SHORT: writer.i16(Number(value)); return
        case TAG.INT: writer.varint ? writer.varInt(Number(value)) : writer.i32(Number(value)); return
        case TAG.LONG: writer.varint ? writer.varLong(BigInt(value)) : writer.i64(value); return
        case TAG.FLOAT: writer.f32(Number(value)); return
        case TAG.DOUBLE: writer.f64(Number(value)); return
        case TAG.STRING: writer.string(String(value)); return
        case TAG.BYTE_ARRAY: {
            writer.varint ? writer.varInt(value.byteLength) : writer.i32(value.byteLength)
            writer.bytes(new Uint8Array(value.buffer, value.byteOffset, value.byteLength))
            return
        }
        case TAG.INT_ARRAY: {
            writer.varint ? writer.varInt(value.length) : writer.i32(value.length)
            for (const entry of value) writer.varint ? writer.varInt(entry | 0) : writer.i32(entry | 0)
            return
        }
        case TAG.LONG_ARRAY: {
            writer.varint ? writer.varInt(value.length) : writer.i32(value.length)
            for (const entry of value) writer.varint ? writer.varLong(BigInt(entry)) : writer.i64(entry)
            return
        }
        case TAG.LIST: {
            const elementType = value[TAG_TYPE] ?? (value.length ? detectType(value[0]) : TAG.END)
            writer.u8(elementType)
            writer.varint ? writer.varInt(value.length) : writer.i32(value.length)
            for (const entry of value) writeTag(writer, elementType, entry)
            return
        }
        case TAG.COMPOUND: {
            for (const [name, entry] of Object.entries(value)) {
                const entryType = detectType(entry)
                writer.u8(entryType)
                writer.string(name)
                writeTag(writer, entryType, entry)
            }
            writer.u8(TAG.END)
            return
        }
        default: throw new TypeError('无法写入的标签类型：' + type)
    }
}

/**
 * 同步序列化 NBT（不处理压缩）。
 * options.endian 默认 "big"；options.rootName 默认 ""（传 false 则不写根名）。
 */
export function serialize(value, options = {}) {
    const endian = options.endian ?? 'big'
    if (endian !== 'big' && endian !== 'little' && endian !== 'little-varint') {
        throw new TypeError('endian 只能是 "big" / "little" / "little-varint"')
    }
    const type = detectType(value)
    if (type !== TAG.COMPOUND && type !== TAG.LIST) {
        throw new TypeError('根标签必须是 Compound 或 List')
    }
    const writer = new Writer(endian)
    writer.u8(type)
    if (options.rootName !== false) writer.string(options.rootName ?? '')
    writeTag(writer, type, value)
    return writer.result()
}

/* ───────────────────────── 压缩（浏览器 Web Streams） ───────────────────────── */

function detectCompression(bytes) {
    if (bytes.length >= 2 && bytes[0] === 0x1F && bytes[1] === 0x8B) return 'gzip'
    if (bytes.length >= 2 && bytes[0] === 0x78) return 'deflate'
    return null
}

async function decompress(bytes, format) {
    if (format === null) return bytes
    if (typeof DecompressionStream === 'undefined') {
        throw new Error('当前环境不支持 DecompressionStream，请传 { compression: null } 并自行解压')
    }
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream(format))
    return new Uint8Array(await new Response(stream).arrayBuffer())
}

async function compress(bytes, format) {
    if (format === null) return bytes
    if (typeof CompressionStream === 'undefined') {
        throw new Error('当前环境不支持 CompressionStream，请传 { compression: null } 自行压缩')
    }
    const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream(format))
    return new Uint8Array(await new Response(stream).arrayBuffer())
}

/* ───────────────────────── 异步读写（带压缩） ───────────────────────── */

/**
 * 读取 NBT：支持 Blob / ArrayBuffer / Uint8Array，自动识别并解压 gzip / deflate。
 * 不传 endian 时自动在 big / little / little-varint 之间尝试。
 */
export async function read(data, options = {}) {
    if (typeof Blob !== 'undefined' && data instanceof Blob) data = await data.arrayBuffer()
    let bytes = toBytes(data)
    const compression = options.compression === undefined ? detectCompression(bytes) : options.compression
    bytes = await decompress(bytes, compression)
    const result = parse(bytes, options)
    return { ...result, compression }
}

/**
 * 写入 NBT：默认不压缩；options.compression 可传 "gzip" / "deflate" / "deflate-raw"。
 */
export async function write(value, options = {}) {
    const compression = options.compression ?? null
    const bytes = serialize(value, options)
    return compress(bytes, compression)
}

export default {
    TAG,
    TAG_TYPE,
    Int8,
    Int16,
    Int32,
    Float32,
    parse,
    serialize,
    read,
    write
}

/* 非模块环境下也能直接取用 */
if (typeof globalThis !== 'undefined') {
    globalThis.NBT = { TAG, TAG_TYPE, Int8, Int16, Int32, Float32, parse, serialize, read, write }
}
