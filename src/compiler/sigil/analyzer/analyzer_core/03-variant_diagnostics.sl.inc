    fn variant_names(self, enumeration: EnumLayout) -> string:
        return ''.join(['Variants are ', ', '.join(enumeration.variants)])

    fn variant_construction(self, layout: RecordLayout) -> string:
        if layout.fields.len() == 0:
            return ''.join(['Write `', layout.source_name, '` alone'])
        let fields: list[string] = []
        for field in layout.fields:
            fields.append(''.join([field.name, ': ...']))
        return ''.join(['Write `', layout.source_name, ' { ', ', '.join(fields), ' }`'])

    fn enum_construction(self, enumeration: EnumLayout) -> string:
        for name in enumeration.variants:
            let layout = self.records.get(enumeration.records.get(name, ''))
            if layout is RecordLayout and layout.fields.len() > 0:
                return self.variant_construction(layout)
        return ''

    fn unknown_variant_field(self, token: Token, layout: RecordLayout, name: string, message: string) -> None:
        self.error(token, 'E0308', message,
                   note=`Variant '{layout.source_name}' does not declare a field named '{name}'`,
                   help=`Use one of the variant's declared fields`)

    fn missing_variant_example(self, enumeration: EnumLayout, name: string) -> string:
        let layout = self.records.get(enumeration.records.get(name, ''))
        if layout is not RecordLayout or layout.fields.len() == 0:
            return name
        let fields: list[string] = []
        for field in layout.fields:
            fields.append(field.name)
        return ''.join([name, ' { ', ', '.join(fields), ' }'])
