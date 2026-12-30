    fn constant_bytes(self, input: list[byte]) -> ConstantValue:
        let items: list[ConstantValue] = []
        for code in input:
            items.append(ConstantValue('byte', int64(code)))
        return ConstantValue(self.records.apply_type('list', ['byte']), items=items)

    fn byte_input(self, value: ConstantValue) -> Result[list[byte], ConstantProblem]:
        let data: list[byte] = []
        for item in value.items:
            if item.kind != 'byte':
                return Err(ConstantProblem { message: 'expected a list of bytes at compile time' })
            data.append(byte(item.number))
        return Ok(data)

    fn constant_digest(self, intrinsic: string, values: list[ConstantValue]) -> Result[ConstantValue, ConstantProblem]:
        if intrinsic == 'sigil_digest_of':
            let data = try self.byte_input(values.get(1))
            let algorithm = values.get(0).number
            return match algorithm:
                0 => Ok(self.constant_bytes(digest.old_md5(data)))
                1 => Ok(self.constant_bytes(digest.old_sha1(data)))
                2 => Ok(self.constant_bytes(digest.sha256(data)))
                3 => Ok(self.constant_bytes(digest.sha512(data)))
                _ => Err(constant_failure('unknown digest algorithm'))
        let first = try self.byte_input(values.get(0))
        if intrinsic == 'sigil_digest_crc32':
            return Ok(ConstantValue('int64', digest.crc32(first)))
        let second = try self.byte_input(values.get(1))
        if intrinsic == 'sigil_digest_same':
            return Ok(boolean_value(digest.same(first, second)))
        return Ok(self.constant_bytes(digest.hmac_sha256(first, second)))
