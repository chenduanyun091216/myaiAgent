"""Execute one workflow node on one connection with an explicit transaction."""

def execute_database_operations(connection, operation, statements, max_rows, cancelled=None, validate_result=None):
    def check_cancelled():
        if cancelled is not None and cancelled.is_set():
            raise RuntimeError('数据库节点已取消或超时，事务已回滚')

    def read_rows(cursor):
        rows = cursor.fetchmany(max_rows)
        return list(rows)

    results = []
    try:
        check_cancelled()
        connection.begin()
        for sql, params in statements:
            check_cancelled()
            with connection.cursor() as cursor:
                if operation == 'procedure':
                    cursor.callproc(sql, params)
                else:
                    cursor.execute(sql, params)
                sets = []
                affected = 0
                while True:
                    if cursor.description:
                        sets.append(read_rows(cursor))
                    else:
                        affected += max(0, cursor.rowcount)
                    if not cursor.nextset():
                        break
                rows = sets[-1] if sets else []
                results.append({'rows': rows, 'row_count': len(rows), 'affected_rows': affected, 'result_sets': sets})
        last = results[-1]
        affected = sum(result['affected_rows'] for result in results)
        result = {'rows': last['rows'], 'row_count': last['row_count'], 'affected_rows': affected,
                  'results': results, 'result_sets': [rows for item in results for rows in item['result_sets']],
                  'value': last['rows'] if operation in {'query', 'procedure'} else affected}
        if validate_result is not None:
            validate_result(result)
        check_cancelled()
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    return result
