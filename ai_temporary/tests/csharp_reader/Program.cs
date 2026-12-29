using System ;
using System.Collections.Generic ;
using System.IO ;
using System.Linq ;
using System.Security.Cryptography ;
using System.Text ;
using System.Text.Json ;

namespace TableMasterCheck
{
	/// <summary>
	/// 出力したフォルダを引数に取り、Schema.json と Expected.json の全項目が、バイナリの内容に一致するかを確かめる。
	/// </summary>
	public static class Program
	{
		private static readonly string[] TypeNames = [ "", "bool", "byte", "sbyte", "short", "ushort", "int", "uint", "long", "ulong", "char", "float", "double", "string" ] ;
		private static int m_checked ;

		public static int Main( string[] folders )
		{
			Console.OutputEncoding = new UTF8Encoding( false ) ;
			foreach( string folder in folders )
			{
				m_checked = 0 ;
				Check( folder ) ;
				Console.WriteLine( $"OK {m_checked}" ) ;
				Console.WriteLine( $"Unity {TableMasterUnity.TableCheck.Run( folder )}" ) ;
			}
			return folders.Length > 0 ? 0 : 1 ;
		}

		private static void Same<T>( T expected, T actual, string place )
		{
			m_checked ++ ;
			if( !EqualityComparer<T>.Default.Equals( expected, actual ) )
			{
				throw new InvalidDataException( $"{place}: {expected} のはずが {actual} でした。" ) ;
			}
		}

		private static void Check( string folder )
		{
			using var schema = JsonDocument.Parse( File.ReadAllBytes( Path.Combine( folder, "Schema.json" ) ) ) ;
			using var expected = JsonDocument.Parse( File.ReadAllBytes( Path.Combine( folder, "Expected.json" ) ) ) ;
			var root = schema.RootElement ;
			var data = new TableDatabase( File.ReadAllBytes( Path.Combine( folder, root.GetProperty( "binary" ).GetString()! ) ) ) ;
			string hash = root.GetProperty( "schemaHash" ).GetString()! ;
			Same( hash, data.Hash, "定義のハッシュ" ) ;
			Same( hash, expected.RootElement.GetProperty( "schemaHash" ).GetString(), "Expected.json のハッシュ" ) ;
			Same( hash, DefinitionHash( root.GetProperty( "tables" ) ), "計算したハッシュ" ) ;
			Same( root.GetProperty( "tables" ).GetArrayLength(), data.Tables.Count, "テーブルの数" ) ;
			foreach( var ( table, item ) in data.Tables.Zip( root.GetProperty( "tables" ).EnumerateArray() ) )
			{
				CheckDefinition( table, item ) ;
			}
			Same( data.Tables.Count, expected.RootElement.GetProperty( "tables" ).GetArrayLength(), "照合するテーブルの数" ) ;
			foreach( var item in expected.RootElement.GetProperty( "tables" ).EnumerateArray() )
			{
				CheckValues( data, data.Tables.Single( t => t.Name == item.GetProperty( "name" ).GetString() ), item ) ;
			}
		}

		private static string DefinitionHash( JsonElement tables )
		{
			var lines = new StringBuilder() ;
			foreach( var table in tables.EnumerateArray() )
			{
				lines.Append( $"table\t{table.GetProperty( "name" )}\t{table.GetProperty( "rowMode" )}\n" ) ;
				foreach( var column in table.GetProperty( "columns" ).EnumerateArray() )
				{
					int nullable = column.GetProperty( "nullable" ).GetBoolean() ? 1 : 0 ;
					lines.Append( $"column\t{column.GetProperty( "name" )}\t{column.GetProperty( "type" )}\t{nullable}\t{column.GetProperty( "length" )}\n" ) ;
				}
				foreach( var key in table.GetProperty( "keys" ).EnumerateArray() )
				{
					int unique = key.GetProperty( "unique" ).GetBoolean() ? 1 : 0 ;
					string columns = string.Join( ',', key.GetProperty( "columns" ).EnumerateArray() ) ;
					lines.Append( $"key\t{key.GetProperty( "name" )}\t{unique}\t{columns}\n" ) ;
				}
			}
			return Convert.ToHexString( SHA256.HashData( Encoding.UTF8.GetBytes( lines.ToString() ) ) ).ToLowerInvariant() ;
		}

		private static void CheckDefinition( TableDatabase.Table table, JsonElement item )
		{
			Same( item.GetProperty( "name" ).GetString(), table.Name, "テーブルの名前" ) ;
			var columns = item.GetProperty( "columns" ).EnumerateArray().ToArray() ;
			var keys = item.GetProperty( "keys" ).EnumerateArray().ToArray() ;
			Same( columns.Length, table.Columns.Length, table.Name ) ;
			Same( keys.Length, table.Keys.Length, table.Name ) ;
			foreach( var ( column, entry ) in table.Columns.Zip( columns ) )
			{
				string place = $"{table.Name}.{column.Name}" ;
				Same( entry.GetProperty( "name" ).GetString(), column.Name, place ) ;
				Same( entry.GetProperty( "type" ).GetString(), TypeNames[ column.Type ], place ) ;
				Same( entry.GetProperty( "nullable" ).GetBoolean(), column.Nullable, place ) ;
				Same( entry.GetProperty( "length" ).GetInt32(), column.Length, place ) ;
			}
			foreach( var ( key, entry ) in table.Keys.Zip( keys ) )
			{
				string place = $"{table.Name} のキー {key.Name}" ;
				Same( entry.GetProperty( "name" ).GetString(), key.Name, place ) ;
				Same( entry.GetProperty( "primary" ).GetBoolean(), key.Primary, place ) ;
				Same( entry.GetProperty( "unique" ).GetBoolean(), key.Unique, place ) ;
				Same( string.Join( ',', entry.GetProperty( "columns" ).EnumerateArray() ), string.Join( ',', key.Columns.Select( c => table.Columns[ c ].Name ) ), place ) ;
			}
		}

		private static void CheckValues( TableDatabase data, TableDatabase.Table table, JsonElement item )
		{
			Same( item.GetProperty( "rowCount" ).GetInt32(), table.Count, table.Name ) ;
			foreach( var row in item.GetProperty( "rows" ).EnumerateArray() )
			{
				int index = row.GetProperty( "index" ).GetInt32() ;
				Same( row.GetProperty( "values" ).EnumerateObject().Count(), table.Columns.Length, table.Name ) ;
				foreach( var column in table.Columns )
				{
					string place = $"{table.Name}[ {index} ].{column.Name}" ;
					var value = row.GetProperty( "values" ).GetProperty( column.Name ) ;
					if( column.Length == 0 )
					{
						Same( Parse( column.Type, value ), data.Value( column, index ), place ) ;
						continue ;
					}
					Same( value.GetArrayLength(), column.Length, place ) ;
					for( int i = 0 ; i < column.Length ; i ++ )
					{
						Same( Parse( column.Type, value[ i ] ), data.Value( column, index * column.Length + i ), place ) ;
					}
				}
			}
			foreach( var lookup in item.GetProperty( "lookups" ).EnumerateArray() )
			{
				var key = table.Keys.Single( k => k.Name == lookup.GetProperty( "key" ).GetString() ) ;
				var values = lookup.GetProperty( "values" ).EnumerateArray().Zip( key.Columns, ( v, c ) => Parse( table.Columns[ c ].Type, v )! ).ToArray() ;
				string indexes = string.Join( ',', lookup.GetProperty( "indexes" ).EnumerateArray() ) ;
				Same( indexes, string.Join( ',', data.Find( table, key, values ).Take( 100 ) ), $"{table.Name} の検索 {lookup}" ) ;
			}
		}

		private static object? Parse( int type, JsonElement value )
		{
			if( value.ValueKind == JsonValueKind.Null )
			{
				return null ;
			}
			return type switch
			{
				1 => value.GetBoolean(),
				10 => value.GetString()!.Single(),
				11 => value.GetSingle(),
				12 => value.GetDouble(),
				13 => value.GetString(),
				_ => Int128.Parse( value.GetRawText() )
			} ;
		}
	}
}
